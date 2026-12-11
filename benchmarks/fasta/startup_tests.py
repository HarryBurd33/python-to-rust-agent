"""Pure/mocked source and startup-series fixtures; no diagnostic Rust execution."""
import ast
import base64
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

HERE=Path(__file__).parent
CONFIG={'host_cpu':2,'target_cpu':3}


def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def frozen(name):
    if (HERE/name).exists():return (HERE/name).read_bytes()
    entry=json.loads((HERE/'bundle.json').read_text())['files'][name]
    return zlib.decompress(base64.b64decode(entry['zlib_base64']))


controls=load(HERE/'startup_controls.py','startup_controls_test')
transform=load(HERE/'startup_transform.py','startup_transform_test')
build=load(HERE/'startup_build.py','startup_builder_test')
old=load(HERE/'accounting_tests.py','old_accounting_fixture')
prior=load(HERE/'python_first_controls.py','unchanged_predecessor_validation')
accounting=load(HERE/'accounting_adapter.py','unchanged_accounting')
placement=load(HERE/'placement_controls.py','unchanged_placement')
ORACLE=build.oracle(json.loads(frozen('contract.json')))


class StartupTests(unittest.TestCase):
    def test_reversible_exact_anchors_oracle_and_helper_boundaries(self):
        source=frozen('candidate/main.rs').decode();derived,changes=transform.transform(source)
        restored=derived
        for change in reversed(changes):restored=restored.replace(change['replacement'],change['anchor'],1)
        self.assertEqual(restored,source);self.assertEqual(len(changes),7)
        for index in range(6):self.assertEqual(derived.count('diagnostic_mark('+str(index)+');'),1)
        self.assertIn('fn main() -> ExitCode {\n    diagnostic_mark(0);\n    let args',derived)
        self.assertIn('diagnostic_mark(4);\n        let mut out',derived)
        self.assertEqual(hashlib.sha256(frozen('source/data/many.fa')).hexdigest(),transform.FIXTURE_SHA256)
        self.assertEqual(len(frozen('source/data/many.fa')),transform.FIXTURE_SIZE)
        self.assertEqual(ORACLE['effects'][0][3],169180)
        self.assertEqual(controls.argv(Path('/fixture'),dict(role='probe')),['/fixture/startup-fasta','fasta','--input','/fixture/startup-fixture/many.fa','--output','report.json'])
        wrong=json.loads(frozen('contract.json'));next(case for case in wrong['cases'] if case['id']=='many')['candidate'][3]='{source}/data/small.fa'
        with self.assertRaises(ValueError):build.oracle(wrong)
        with self.assertRaises(ValueError):transform.transform(source+'\n')
        duplicated=source+changes[1]['anchor']
        with patch.object(transform,'SOURCE_SHA256',hashlib.sha256(duplicated.encode()).hexdigest()):
            with self.assertRaisesRegex(ValueError,'exact-once'):transform.transform(duplicated)
        bad=json.loads(frozen('contract.json'));next(case for case in bad['cases'] if case['id']=='many')['expect']['effects'][0][4]='0'*64
        with self.assertRaises(ValueError):build.oracle(bad)
        helper=(HERE/'startup_marks.c').read_text();before=helper[:helper.index('int startup_emit')]
        self.assertNotIn('snprintf',before);self.assertNotIn('sched_get',before);self.assertNotIn('write(1',before)
        self.assertIn('char line[1999]',helper)

    def test_schedule_contrasts_extrema_and_nineteen_quantities(self):
        rows=controls.schedule();self.assertEqual(len(rows),36)
        self.assertEqual(Counter((row['condition'],row['position']) for row in rows),Counter({(c,p):1 for c in range(6) for p in range(6)}))
        transitions=Counter()
        for block in range(6):
            row=[v['condition'] for v in rows if v['block']==block];transitions.update(zip(row,row[1:]))
        self.assertEqual(len(transitions),30);self.assertTrue(all(v==1 for v in transitions.values()))
        keys=('full_wall',)+controls.WALL_NAMES+('waited_cpu',)+controls.CPU_NAMES;self.assertEqual(len(keys),19)
        pairs=[]
        for ordinal,row in enumerate(rows):
            p,g=row['predecessor'],row['gap_index'];value=(0,2,5)[p]+g*(p+1)
            pairs.append(dict(row,ordinal=ordinal,actual_gap_seconds=row['minimum_gap'],probe={'metrics':{key:value for key in keys}},
                predecessor={'target_cpu_seconds':0,'observation':{'elapsed_seconds':1,'peak_rss_bytes':None,'accounting_receipt':{}}}))
        summary=controls.summarize(pairs);self.assertEqual(len(summary['contrasts']),5)
        expected={'duration':2.5,'imports_minus_long_sleep':3.5,'assigned_gap':2,'duration_by_gap':1,'imports_by_gap':1}
        for label,value in expected.items():self.assertEqual(summary['contrasts'][label]['full_wall']['raw_by_block'],[value]*6)
        self.assertEqual(sum(len(values['raw_by_block']) for metrics in summary['contrasts'].values() for values in metrics.values()),570)
        for cell in summary['cells']:
            self.assertEqual(cell['within_cell_extrema']['fastest_ordinal'],cell['within_cell_extrema']['slowest_ordinal'])

    def observation(self,root,row,cwd,start):
        role=row['role'];observed=old.PairTests.observation(root,role,'sleeping',start)
        account=observed['accounting_receipt'];raw=old.placement.report()+json.dumps(account).encode()+b'\n'
        with patch.object(accounting.os,'sysconf',return_value=4096):rss,mask,account=accounting.decode_accounting(raw,100,3)
        observed.update(argv=controls.argv(root,row),cwd=str(cwd),private_report_raw=raw.decode(),supervisor_pid=100,rss_receipt=rss,placement_receipt=mask,
            accounting_receipt=account,wait4_ru_maxrss=4096,peak_rss_bytes=4096*1024)
        if role=='predecessor':
            p=row['predecessor']
            if p==2:output={'condition':'E','pid':101,'cpus':[3],'version':[3,15,0],'modules':list(prior.MODULES)}
            else:output=json.loads(observed['version_output']);output.update(mode='sleeping',budget_us=(500,250000)[p])
            text=json.dumps(output);observed['effects']=None
        else:
            trace={'v':1,'pid':101,'n':1,'c':3,'a':3,'m':[[account['fork_monotonic_ns']+10000+i*100000,0,100+i*50,0,0]+[i//2]*6 for i in range(6)]}
            text=ORACLE['stdout']+json.dumps(trace,separators=(',',':'))
            # A mocked physical report hash is used; no FASTA/report implementation runs here.
            target=cwd/'report.json';target.write_bytes(b'R'*169180);target.chmod(0o644)
            observed['effects']=ORACLE['effects']
        observed['version_output']=text;data=(text+'\n').encode();observed['stdout']={'size':len(data),'sha256':hashlib.sha256(data).hexdigest()}
        return observed

    def probe_fixture(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);root=Path(temporary.name);cwd=root/'probe';cwd.mkdir()
        row=dict(controls.schedule()[0],role='probe',cwd=str(cwd),parent_before=[2],parent_after=[2],deadline_monotonic=4)
        row['observation']=self.observation(root,row,cwd,1);return root,row

    @staticmethod
    def update_trace(row,trace):
        text=ORACLE['stdout']+json.dumps(trace,separators=(',',':'));raw=(text+'\n').encode()
        row['observation'].update(version_output=text,stdout={'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})

    def checked(self,root,row,mock_report=True):
        original=controls.sha
        def sha(path):return ORACLE['effects'][0][4] if Path(path).name=='report.json' else original(path)
        with patch.object(accounting.os,'sysconf',return_value=4096),patch.object(controls,'sha',side_effect=sha if mock_report else original):
            controls.validate(row,root,CONFIG,ORACLE,accounting,prior,placement)

    def test_marker_boundary_signed_cpu_and_original_file_refusal(self):
        root,row=self.probe_fixture();trace=json.loads(row['observation']['version_output'][len(ORACLE['stdout']):])
        for mark,cpu in zip(trace['m'],(352,351,400,450,500,501)):mark[2]=cpu
        self.update_trace(row,trace);self.checked(root,row)
        self.assertEqual(sum(row['signed_cpu_components_us'].values()),500)
        self.assertEqual(row['signed_cpu_components_us']['cpu_args_paths'],-1)
        self.assertEqual(row['signed_cpu_components_us']['cpu_trace_exit'],-1)
        self.assertEqual(len(row['metrics']),19)
        with self.assertRaisesRegex(ValueError,'Physical'):self.checked(root,row,False)
        row['observation']['effects']=[]
        with self.assertRaises(ValueError):self.checked(root,row)

    def test_marker_pid_units_order_prefix_and_counter_failures(self):
        for failure in ('pid','cpu','count','unit','clock','counter','prefix','truncated'):
            root,row=self.probe_fixture();trace=json.loads(row['observation']['version_output'][len(ORACLE['stdout']):])
            if failure=='pid':trace['pid']=102
            elif failure=='cpu':trace['a']=2
            elif failure=='count':trace['m'].pop()
            elif failure=='unit':trace['m'][0][2]=1000000
            elif failure=='clock':trace['m'][0][0]=row['observation']['accounting_receipt']['fork_monotonic_ns']-1
            elif failure=='counter':trace['m'][1][5]=9
            self.update_trace(row,trace)
            if failure in ('prefix','truncated'):
                text=row['observation']['version_output'];text='X'+text[1:] if failure=='prefix' else text[:-3]
                raw=(text+'\n').encode();row['observation'].update(version_output=text,stdout={'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
            with self.subTest(failure=failure),self.assertRaises(ValueError):self.checked(root,row)

    def fixture(self,failure=None):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);root=Path(temporary.name);clock=[1.0];events=[];last_end=[0]
        script=root/'python_startup.py';script.write_bytes((HERE/'python_startup.py').read_bytes())
        production=root/'optimize-linux-accounting.py';production.write_text('# production fixture\n');digest=controls.sha(production);bindings={str(i):'0'*64 for i in range(55)}
        (root/'accounting-provenance.json').write_text(json.dumps({'production_filename':production.name,'derivative_sha256':digest,'binding':bindings}))
        (root/'startup-series-setup.json').write_text(json.dumps({'production_evaluator':production.name,'production_evaluator_sha256':digest,'production_bindings':bindings,'diagnostic_files':{'python_startup.py':controls.sha(script)}}))
        (root/'startup-oracle.json').write_text(json.dumps(ORACLE))
        plans=iter(controls.schedule());active=[None];real_sha=controls.sha
        def fake_sha(path):return ORACLE['effects'][0][4] if Path(path).name=='report.json' else real_sha(path)
        def save(path,value):events.append('save');path.write_text(json.dumps(value))
        def measure(args,cwd,environment,deadline,**kwargs):
            role='probe' if Path(args[0]).name=='startup-fasta' else 'predecessor';events.append('measure '+role)
            if role=='predecessor':active[0]=next(plans);self.assertEqual(len(list((root/'startup-work').iterdir())),36)
            self.assertEqual(kwargs['record_effects'],role=='probe');self.assertTrue(kwargs['capture_version']);self.assertLessEqual(deadline,61)
            if role=='probe' and failure=='probe':raise RuntimeError('probe failed')
            start=last_end[0]+.001 if role=='probe' and failure=='gap' else clock[0]
            row=dict(active[0],role=role);observed=self.observation(root,row,cwd,start);clock[0]=observed['finished_monotonic']
            if role=='predecessor':last_end[0]=observed['finished_monotonic']
            if failure=='deadline':clock[0]=100
            return observed
        module=SimpleNamespace(save=save,measure=measure,runtime_environment=lambda:{})
        with patch.object(controls,'load',side_effect=[module,accounting,prior,placement,SimpleNamespace(require_parent=lambda cpu:[cpu])]), \
             patch.object(controls,'sha',side_effect=fake_sha),patch.object(accounting.os,'sysconf',return_value=4096), \
             patch.object(controls.time,'monotonic',side_effect=lambda:clock[0]),patch.object(controls.time,'sleep',side_effect=lambda delay:clock.__setitem__(0,clock[0]+delay)), \
             patch.object(controls.os,'sched_getaffinity',return_value={2},create=True):
            if failure:
                with self.assertRaisesRegex(RuntimeError,'Startup diagnostic failed'):controls.run(root,CONFIG)
            else:self.assertTrue(controls.run(root,CONFIG)['passed'])
        return json.loads((root/'startup-controls.json').read_text()),events

    def test_exact_36_plus_36_no_between_call_validation_and_partial_bounds(self):
        result,events=self.fixture();self.assertEqual(result['completed_calls'],72);self.assertEqual(len(result['pairs']),36)
        for index,event in enumerate(events):
            if event=='measure predecessor':self.assertEqual(events[index+1],'measure probe')
        for failure in ('probe','gap','deadline'):
            result,events=self.fixture(failure);self.assertFalse(result['passed']);self.assertEqual(len(result['pairs']),1);self.assertIn('functional_error',result['pairs'][0])

    def test_actual_archive_build_commands_identity_and_failures(self):
        for failure in (None,'members','member_bytes','archive_exit','archive_timeout'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);directory=root/'startup-source';directory.mkdir();calls=[]
                tool=root/'ar';tool.write_bytes(b'archive tool');rust=root/'rustc';rust.write_bytes(b'rust')
                obj=b'\x7fELF\x00\xff\x80native object';library=b'!<arch>\nprivate fixture'
                def run(command,**kwargs):
                    calls.append(command);self.assertNotIn('text',kwargs);self.assertEqual(kwargs['timeout'],45)
                    out=b''
                    if '-c' in command:(root/'startup_marks.o').write_bytes(obj)
                    if 'rcsD' in command:
                        if failure=='archive_timeout':raise build.subprocess.TimeoutExpired(command,45,output=b'partial')
                        (root/'libstartup_marks.a').write_bytes(library)
                    if len(command)>1 and command[1]=='t':out=b'wrong.o\n' if failure=='members' else b'startup_marks.o\n'
                    if len(command)>1 and command[1]=='p':out=b'wrong' if failure=='member_bytes' else obj
                    return SimpleNamespace(returncode=1 if failure=='archive_exit' and 'rcsD' in command else 0,stdout=out,stderr=b'')
                previous=SimpleNamespace(sha=lambda path:hashlib.sha256(Path(path).read_bytes()).hexdigest())
                with patch.object(build.shutil,'which',side_effect=lambda name,path:str(tool) if name=='ar' else '/fixture/cc'),patch.object(build.subprocess,'run',side_effect=run):
                    if failure:
                        with self.assertRaises(RuntimeError):build.compile_diagnostic(root,directory,rust,{'PATH':'/sanitized'},previous)
                    else:
                        records,identity=build.compile_diagnostic(root,directory,rust,{'PATH':'/sanitized'},previous)
                        rust_command=next(command for command in calls if command[0]==str(rust))
                        self.assertEqual(rust_command,[str(rust),'--edition=2021','-C','opt-level=3','-C','debug-assertions=no',str(directory/'main.rs'),'-o',str(root/'startup-fasta'),'-L','native='+str(root),'-l','static=startup_marks'])
                        self.assertFalse(any('link-arg=' in item for command in calls for item in command))
                        self.assertEqual(calls[1][1:-1],['-O2','-std=c11','-Wall','-Wextra','-Werror','-c',str(root/'startup_marks.c'),'-o'])
                        self.assertEqual(calls[3],[str(tool),'rcsD',str(root/'libstartup_marks.a'),str(root/'startup_marks.o')])
                        self.assertEqual(identity['archive_sha256'],hashlib.sha256(library).hexdigest())
                        self.assertEqual(identity['member_sha256'],hashlib.sha256(obj).hexdigest())
                        self.assertEqual(identity['tool_sha256'],previous.sha(tool))
                        self.assertEqual(records[5]['stdout_size'],len(obj));self.assertNotIn('stdout',records[5])
                retained=json.loads((root/'startup-build.json').read_text());self.assertTrue(retained)
                if failure:self.assertFalse(any(command[0]==str(rust) for command in calls))
        source=(HERE/'startup_build.py').read_text();self.assertIn("'libstartup_marks.a','startup-fasta'",source);self.assertIn('startup_archive=archive_identity',source)

    def test_production_identity_and_unchanged_main_builder_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'optimize-linux-accounting.py';path.write_text('# fixed\n');digest=controls.sha(path);bindings={str(i):'0'*64 for i in range(55)}
            (root/'accounting-provenance.json').write_text(json.dumps({'production_filename':path.name,'derivative_sha256':digest,'binding':bindings}))
            manifest={'production_evaluator':path.name,'production_evaluator_sha256':digest,'production_bindings':bindings,'diagnostic_files':{}}
            for field,value in (('production_evaluator','other.py'),('production_evaluator_sha256','0'*64),('production_bindings',{})):
                (root/'startup-series-setup.json').write_text(json.dumps(dict(manifest,**{field:value})))
                with patch.object(controls,'load') as imported:
                    with self.assertRaisesRegex(RuntimeError,'before import'):controls.run(root,CONFIG)
                imported.assert_not_called()
        def main_ast(path):return next(node for node in ast.parse(path.read_text()).body if isinstance(node,ast.FunctionDef) and node.name=='main')
        self.assertEqual(ast.dump(main_ast(HERE/'run_accounting.py'),include_attributes=False),ast.dump(main_ast(HERE/'run_startup.py'),include_attributes=False))
        text=(HERE/'run_startup.py').read_text();self.assertIn("str(root/'accounting_tests.py')",text);self.assertIn('diagnostics.qualify(root)',text)
        self.assertNotIn("load(root/'output_controls.py'",text)


if __name__=='__main__':unittest.main(verbosity=2)
