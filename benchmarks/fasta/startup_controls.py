"""Exactly 36 diagnostic Rust launches, with fixed predecessor/gap assignments."""
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import stat
import statistics
import sys
import time

WALL_NAMES=('preparation','launch','startup','args_paths','checks_read','parse_hash','report_write','stdout_result','trace_exit','finish')
CPU_NAMES=('cpu_before_main','cpu_args_paths','cpu_checks_read','cpu_parse_hash','cpu_report_write','cpu_stdout_result','cpu_trace_exit')


def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_production(root,manifest):
    old=json.loads((root/'accounting-provenance.json').read_text());name='optimize-linux-accounting.py'
    if (manifest.get('production_evaluator')!=name or old.get('production_filename')!=name
        or manifest.get('production_evaluator_sha256')!=old.get('derivative_sha256') or sha(root/name)!=old.get('derivative_sha256')
        or len(old.get('binding',{}))!=55 or manifest.get('production_bindings')!=old.get('binding')):
        raise RuntimeError('Production identity mismatch before import')
    return name


def schedule():
    return [{'block':block,'position':position,'condition':cell,'predecessor':cell//2,'gap_index':cell%2,'minimum_gap':(0.0013,0.002)[cell%2]}
        for block in range(6) for position,cell in enumerate([(value+block)%6 for value in (0,1,5,2,4,3)])]


def argv(root,row):
    if row['role']=='probe':return [str(root/'startup-fasta'),'fasta','--input',str(root/'startup-fixture/small.fa'),'--output','report.json']
    if row['predecessor']==2:return [sys.executable,str(root/'python_startup.py')]
    return [str(root/'crossover-predecessor'),'sleeping',str((500,250000)[row['predecessor']])]


def cpu_us(value):return (value['user_sec']+value['system_sec'])*1000000+value['user_usec']+value['system_usec']


def validate(row,root,config,oracle,accounting,prior,placement):
    observed=row['observation']
    if (observed['argv']!=argv(root,row) or observed['cwd']!=row['cwd'] or observed['exit_code']!=0 or observed['timeout']
        or observed['residual_process_group'] or observed['instrument_error'] or observed['placement_mode']!='split' or observed['timing_mode']!='pidfd'):
        raise ValueError('Startup diagnostic execution/argv/cwd failed')
    if row['parent_before']!=[config['host_cpu']] or row['parent_after']!=[config['host_cpu']]:raise ValueError('Harness left H')
    rss,mask,account=accounting.decode_accounting(observed['private_report_raw'].encode(),observed['supervisor_pid'],config['target_cpu'])
    if rss!=observed['rss_receipt'] or mask!=observed['placement_receipt'] or account!=observed['accounting_receipt']:raise ValueError('Private evidence mismatch')
    parent=accounting.phases(observed['started_monotonic'],observed['pre_popen_monotonic'],observed['popen_return_monotonic'],observed['finished_monotonic'],account)
    if parent!=observed['exclusive_phases_seconds'] or observed['elapsed_seconds']!=observed['finished_monotonic']-observed['started_monotonic'] or observed['finished_monotonic']>row['deadline_monotonic']:raise ValueError('Outer timing/deadline failed')
    if row['role']=='predecessor':
        p=row['predecessor'];original=dict(row,condition=(1,3,4)[p],mode='python' if p==2 else 'sleeping',budget_us=None if p==2 else (500,250000)[p])
        prior.validate_call(original,config,root,accounting,placement)
        row['target_cpu_seconds']=cpu_us(account)/1e6;return
    raw=(observed['version_output']+'\n').encode()
    prefix=oracle['stdout'].encode()
    if (len(raw)>2048 or not raw.startswith(prefix) or raw.count(b'\n')!=2
        or observed['stdout']!={'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
        or observed['stderr']!={'size':0,'sha256':hashlib.sha256(b'').hexdigest()}):raise ValueError('Original prefix/trace stdout signature failed')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate trace key')
            result[key]=value
        return result
    trace=json.loads(raw[len(prefix):],object_pairs_hook=unique)
    if (not isinstance(trace,dict) or set(trace)!={'v','pid','n','c','a','m'} or any(type(trace[key]) is not int for key in ('v','pid','n','c','a'))
        or trace['v']!=1 or trace['pid']!=rss['target_pid'] or trace['n']!=1 or trace['c']!=config['target_cpu'] or trace['a']!=config['target_cpu']
        or not isinstance(trace['m'],list) or len(trace['m'])!=6):raise ValueError('Trace version/PID/mask/mark count failed')
    times=[];cpus=[];previous_counters=None
    for mark in trace['m']:
        if not isinstance(mark,list) or len(mark)!=11 or any(type(v) is not int or not 0<=v<(1<<63) for v in mark) or mark[2]>=1000000 or mark[4]>=1000000:
            raise ValueError('Trace mark units/types/ranges failed')
        times.append(mark[0]);cpus.append((mark[1]+mark[3])*1000000+mark[2]+mark[4])
        counters=mark[5:]
        if previous_counters is not None and any(a>b for a,b in zip(previous_counters,counters)):raise ValueError('Trace counters regressed')
        previous_counters=counters
    if not account['fork_monotonic_ns']<=times[0] or times!=sorted(times) or times[-1]>account['reap_monotonic_ns']:raise ValueError('Native trace mark order failed')
    q=cpu_us(account);sequence=cpus+[q]
    if any(a>b+2 for a,b in zip(sequence,sequence[1:])):raise ValueError('Trace CPU regressed beyond 2 us')
    if any(value>account[key] for value,key in zip(previous_counters,accounting.COUNTERS)):raise ValueError('Trace counters exceed waited usage')
    components=[cpus[0]]+[b-a for a,b in zip(sequence,sequence[1:])]
    if sum(components)!=q:raise ValueError('Signed CPU reconstruction failed')
    endpoints=[observed['started_monotonic'],observed['pre_popen_monotonic'],account['fork_monotonic_ns']/1e9]+[v/1e9 for v in times]+[account['reap_monotonic_ns']/1e9,observed['finished_monotonic']]
    wall=[b-a for a,b in zip(endpoints,endpoints[1:])]
    if any(value<0 for value in wall) or not math.isclose(math.fsum(wall),observed['elapsed_seconds'],abs_tol=1e-9,rel_tol=0):raise ValueError('Ten wall intervals fail reconstruction')
    row['trace']=trace;row['signed_cpu_components_us']=dict(zip(CPU_NAMES,components))
    row['metrics']={'full_wall':observed['elapsed_seconds'],**dict(zip(WALL_NAMES,wall)),'waited_cpu':q/1e6,**{key:value/1e6 for key,value in zip(CPU_NAMES,components)}}
    if observed['effects']!=oracle['effects']:raise ValueError('Original report effects differ')
    cwd=Path(row['cwd']);target=cwd/'report.json'
    if {p.name for p in cwd.iterdir()}!={'report.json'}:raise ValueError('Unexpected diagnostic directory member')
    info=target.lstat();effect=oracle['effects'][0]
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=effect[2] or info.st_size!=effect[3] or sha(target)!=effect[4]:raise ValueError('Physical original report identity failed')


def summarize(pairs):
    keys=tuple(pairs[0]['probe']['metrics']);result={'cells':[],'contrasts':{}}
    def stats(values):
        median=statistics.median(values);width=max(values)-min(values)
        return {'raw':values,'median':median,'range':width,'range_over_median':width/median if median else None}
    for condition in range(6):
        group=[pair for pair in pairs if pair['condition']==condition]
        fastest=min(group,key=lambda p:(p['probe']['metrics']['full_wall'],p['ordinal']))
        slowest=min(group,key=lambda p:(-p['probe']['metrics']['full_wall'],p['ordinal']))
        result['cells'].append({'condition':condition,'metrics':{key:stats([pair['probe']['metrics'][key] for pair in group]) for key in keys},
            'actual_gaps':[pair['actual_gap_seconds'] for pair in group],
            'predecessor_exposure':[{'wall':pair['predecessor']['observation']['elapsed_seconds'],'cpu':pair['predecessor']['target_cpu_seconds'],
                'rss':pair['predecessor']['observation']['peak_rss_bytes'],'accounting':pair['predecessor']['observation']['accounting_receipt']} for pair in group],
            'within_cell_extrema':{'fastest_ordinal':fastest['ordinal'],'slowest_ordinal':slowest['ordinal'],
                'fastest_waited_cpu':fastest['probe']['metrics']['waited_cpu'],'slowest_waited_cpu':slowest['probe']['metrics']['waited_cpu'],
                'signed_slow_minus_fast':{key:slowest['probe']['metrics'][key]-fastest['probe']['metrics'][key] for key in keys}}})
    labels=('duration','imports_minus_long_sleep','assigned_gap','duration_by_gap','imports_by_gap')
    for label in labels:result['contrasts'][label]={}
    for key in keys:
        values={label:[] for label in labels}
        for block in range(6):
            cells={pair['condition']:pair['probe']['metrics'][key] for pair in pairs if pair['block']==block}
            d0=cells[2]-cells[0];d1=cells[3]-cells[1];p0=cells[4]-cells[2];p1=cells[5]-cells[3]
            row=((d0+d1)/2,(p0+p1)/2,((cells[1]-cells[0])+(cells[3]-cells[2])+(cells[5]-cells[4]))/3,d1-d0,p1-p0)
            for label,value in zip(labels,row):values[label].append(value)
        for label in labels:
            raw=values[label];result['contrasts'][label][key]={'raw_by_block':raw,'median':statistics.median(raw),'signs':[(v>0)-(v<0) for v in raw]}
    return result


def run(root,config):
    manifest=json.loads((root/'startup-series-setup.json').read_text());name=verify_production(root,manifest)
    if any(sha(root/path)!=digest for path,digest in manifest['diagnostic_files'].items()):raise RuntimeError('Startup diagnostic identity changed')
    module=load(root/name,'_same_production');accounting=load(root/'accounting_adapter.py','_same_accounting');prior=load(root/'python_first_controls.py','_same_predecessors')
    placement=load(root/'placement_controls.py','_same_masks');affinity=load(root/'placement_config.py','_same_affinity')
    oracle=json.loads((root/'startup-oracle.json').read_text())
    probe_root=root/'startup-work';probe_root.mkdir();directories=[]
    for index in range(36):
        cwd=probe_root/f'probe-{index:02d}';cwd.mkdir()
        if any(cwd.iterdir()):raise RuntimeError('Startup directory not fresh')
        directories.append(cwd)
    pred=root/'startup-predecessor-work';pred.mkdir()
    result={'planned_diagnostic_rust_calls':36,'planned_predecessors':36,'performance_selection':False,'passed':False,'pairs':[]}
    start=time.monotonic();stop=start+60;result.update(series_started_monotonic=start,series_deadline_monotonic=stop)
    module.save(root/'startup-controls.json',result)
    def persist(pair,index):module.save(root/f'startup-pair-{index:02d}.json',pair);module.save(root/'startup-controls.json',result)
    try:
        for index,plan in enumerate(schedule()):
            pair=dict(plan,ordinal=index)
            try:
                for role in ('predecessor','probe'):
                    if role=='probe':
                        due=math.nextafter(pair['predecessor']['observation']['finished_monotonic']+plan['minimum_gap'],math.inf)
                        while True:
                            now=time.monotonic()
                            if now>=stop:raise RuntimeError('Startup series deadline during gap')
                            if now>=due:break
                            time.sleep(min(due-now,stop-now))
                    cwd=directories[index] if role=='probe' else pred;row=dict(plan,role=role,cwd=str(cwd));pair[role]=row
                    before=time.monotonic()
                    if before>=stop:raise RuntimeError('Startup series deadline exhausted')
                    row['deadline_monotonic']=min(stop,before+3);row['parent_before']=affinity.require_parent(config['host_cpu'])
                    row['expected_script_sha256']=manifest['diagnostic_files']['python_startup.py']
                    try:row['observation']=module.measure(argv(root,row),cwd,module.runtime_environment(),row['deadline_monotonic'],capture_version=True,record_effects=role=='probe')
                    finally:row['parent_after']=sorted(os.sched_getaffinity(0))
                for role in ('predecessor','probe'):validate(pair[role],root,config,oracle,accounting,prior,placement)
                gap=pair['probe']['observation']['started_monotonic']-pair['predecessor']['observation']['finished_monotonic'];pair['actual_gap_seconds']=gap
                if not math.isfinite(gap) or gap<plan['minimum_gap'] or time.monotonic()>stop:raise RuntimeError('Startup gap/deadline failed')
            except BaseException as error:
                pair['functional_error']=repr(error);result['pairs'].append(pair);persist(pair,index)
                if not isinstance(error,Exception):raise
                raise RuntimeError('Startup diagnostic failed; no production comparison started') from error
            result['pairs'].append(pair);persist(pair,index)
    finally:
        result['series_finished_monotonic']=time.monotonic();result['parent_after']=sorted(os.sched_getaffinity(0));module.save(root/'startup-controls.json',result)
    result['completed_calls']=sum('observation' in pair.get(role,{}) for pair in result['pairs'] for role in ('predecessor','probe'))
    result['summary']=summarize(result['pairs']);result['passed']=len(result['pairs'])==36 and result['completed_calls']==72 and result['series_finished_monotonic']<=stop and result['parent_after']==[config['host_cpu']]
    module.save(root/'startup-controls.json',result)
    if not result['passed']:raise RuntimeError('Startup series incomplete; no production comparison started')
    return result
