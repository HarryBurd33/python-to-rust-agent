"""Build a reversible diagnostic Rust copy and bind the retained many oracle."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

FILES=('startup_transform.py','startup_marks.c','startup_build.py','startup_controls.py','startup_tests.py','run_startup.py')


def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def oracle(contract):
    case=next((case for case in contract['cases'] if case['id']=='many'),None)
    expected=case['expect'] if case else None
    import hashlib
    arguments=['fasta','--input','{source}/data/many.fa','--output','report.json']
    if (not expected
        or case['candidate']!=['{build}/fasta']+arguments
        or case['baseline']!=['{python}','{source}/research_tools.py']+arguments
        or expected['exit_code']!=0
        or expected['stderr']!=''
        or len(expected['stdout'].encode())!=49
        or hashlib.sha256(expected['stdout'].encode()).hexdigest()!='869f8c885b1eb08346d38877be5e10df0790e12debcaa917e92cb82066abc05a'
        or expected['effects']!=[['report.json','file',0o644,169180,'6e21c94617328fedb760115055203042df7763a6cc7858793ff3b53cf00feccf']]):
        raise ValueError('Retained original many oracle identity mismatch')
    return expected


def compile_diagnostic(root,directory,rust,environment,previous):
    cc=shutil.which('cc',path=environment.get('PATH',''));ar=shutil.which('ar',path=environment.get('PATH',''))
    if not cc or not ar:raise RuntimeError('Diagnostic C/archive tool missing from build PATH')
    archive=root/'libstartup_marks.a';obj=root/'startup_marks.o'
    commands=[[cc,'--version'],[cc,'-O2','-std=c11','-Wall','-Wextra','-Werror','-c',str(root/'startup_marks.c'),'-o',str(obj)],
        [ar,'--version'],[ar,'rcsD',str(archive),str(obj)],[ar,'t',str(archive)],[ar,'p',str(archive),'startup_marks.o'],
        [str(rust),'--edition=2021','-C','opt-level=3','-C','debug-assertions=no',str(directory/'main.rs'),'-o',str(root/'startup-fasta'),'-L','native='+str(root),'-l','static=startup_marks'],
        ['readelf','-h',str(root/'startup-fasta')],['readelf','-l',str(root/'startup-fasta')],['readelf','-d',str(root/'startup-fasta')]]
    records=[]
    def save(): (root/'startup-build.json').write_text(json.dumps(records,indent=2)+'\n')
    def text(value):return value.decode(errors='replace') if isinstance(value,bytes) else (value or '')
    for index,command in enumerate(commands):
        try:
            result=subprocess.run(command,env=environment,capture_output=True,timeout=45)
            record={'argv':command,'returncode':result.returncode,'stderr':text(result.stderr)}
            if index==5:
                import hashlib
                record.update(stdout_size=len(result.stdout),stdout_sha256=hashlib.sha256(result.stdout).hexdigest())
            else:record['stdout']=text(result.stdout)
        except subprocess.TimeoutExpired as error:
            record={'argv':command,'timeout':True,'stderr':text(error.stderr)}
            if index==5:
                import hashlib
                raw=error.stdout or b'';record.update(stdout_size=len(raw),stdout_sha256=hashlib.sha256(raw).hexdigest())
            else:record['stdout']=text(error.stdout)
            records.append(record);save()
            raise RuntimeError('Startup diagnostic build timed out') from error
        except OSError as error:
            records.append({'argv':command,'launch_error':str(error)});save();raise RuntimeError('Startup diagnostic tool launch failed') from error
        records.append(record);save()
        if result.returncode:raise RuntimeError('Startup diagnostic build/inspection failed')
        if index==4 and record['stdout'].splitlines()!=['startup_marks.o']:
            record['identity_error']='Archive must contain exactly startup_marks.o';save();raise RuntimeError(record['identity_error'])
        if index==5 and result.stdout!=obj.read_bytes():
            record['identity_error']='Archive member differs from freshly compiled object';save();raise RuntimeError(record['identity_error'])
    return records,{'tool':ar,'tool_sha256':previous.sha(Path(ar)),'archive':'libstartup_marks.a','archive_sha256':previous.sha(archive),
        'member':'startup_marks.o','member_sha256':previous.sha(obj),'deterministic_mode':'rcsD'}


def build(root,production):
    package=Path(__file__).parent;previous=load(package/'python_first_build.py','_retained_control_builder');manifest=previous.build(root,production)
    for name in FILES:shutil.copyfile(package/name,root/name)
    controls=load(root/'startup_controls.py','_startup_identity_guard');controls.verify_production(root,manifest)
    module=load(root/'optimize-linux-accounting.py','_unchanged_production_environment');environment=module.runtime_environment()
    transform=load(root/'startup_transform.py','_reversible_rust_transform')
    directory=root/'startup-source';directory.mkdir()
    original=(root/'candidate/main.rs').read_text();derived,changes=transform.transform(original)
    (directory/'original.rs').write_text(original);(directory/'main.rs').write_text(derived)
    (root/'startup-transform.json').write_text(json.dumps(changes,indent=2)+'\n')
    fixture=root/'startup-fixture';fixture.mkdir(mode=0o700);private=fixture/'many.fa'
    source=root/'source/data/many.fa'
    if previous.sha(source)!=transform.FIXTURE_SHA256 or source.stat().st_size!=transform.FIXTURE_SIZE:raise RuntimeError('Frozen many input identity changed')
    shutil.copyfile(source,private);private.chmod(0o600)
    if previous.sha(private)!=transform.FIXTURE_SHA256 or private.stat().st_size!=transform.FIXTURE_SIZE or private.stat().st_ino==source.stat().st_ino:raise RuntimeError('Private many fixture is not a distinct correct copy')
    expected=oracle(json.loads((root/'contract.json').read_text()));(root/'startup-oracle.json').write_text(json.dumps(expected,indent=2)+'\n')
    proof=json.loads((root/'compiler-preflight.json').read_text());rust=Path(proof['selected_compiler'])
    if not proof['passed'] or not rust.is_absolute() or not rust.is_file() or not os.access(rust,os.X_OK):raise RuntimeError('Pinned Rust preflight missing')
    original_build=['rustc','--edition=2021','-C','opt-level=3','-C','debug-assertions=no','{candidate}/main.rs','-o','{build}/fasta']
    if json.loads((root/'contract.json').read_text())['build']!=original_build:raise RuntimeError('Original Rust build flags changed')
    records,archive_identity=compile_diagnostic(root,directory,rust,environment,previous)
    elf=previous.elf_identity(records[-3]['stdout'],records[-2]['stdout'],records[-1]['stdout'])
    interpreter=Path(elf['interpreter']);elf.update(interpreter_realpath=str(interpreter.resolve()),interpreter_sha256=previous.sha(interpreter))
    names=FILES+('startup-source/original.rs','startup-source/main.rs','startup-transform.json','startup-fixture/many.fa','startup-oracle.json','startup_marks.o','libstartup_marks.a','startup-fasta','startup-build.json','compiler-preflight.json','python-first-setup.json')
    files=dict(manifest['diagnostic_files']);files.update({name:previous.sha(root/name) for name in names})
    new=dict(manifest,diagnostic_files=files,startup_archive=archive_identity,startup_elf=elf,rust_compiler=str(rust),rust_compiler_sha256=previous.sha(rust),
        original_contract_sha256=previous.sha(root/'contract.json'),oracle_case='many',fixture=str(private),
        trace_schema={'v':1,'mark_fields':['wall_ns','user_sec','user_usec','system_sec','system_usec','minor_faults','major_faults','block_inputs','block_outputs','voluntary_switches','involuntary_switches']},
        previous_manifest_sha256=previous.sha(root/'python-first-setup.json'))
    (root/'startup-series-setup.json').write_text(json.dumps(new,indent=2)+'\n');return new
