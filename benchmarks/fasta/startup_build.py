"""Build a reversible diagnostic Rust copy and bind the retained small oracle."""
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
    case=next((case for case in contract['cases'] if case['id']=='small'),None)
    expected=case['expect'] if case else None
    import hashlib
    if (not expected or expected['exit_code']!=0 or expected['stderr']!='' or len(expected['stdout'].encode())!=49
        or hashlib.sha256(expected['stdout'].encode()).hexdigest()!='869f8c885b1eb08346d38877be5e10df0790e12debcaa917e92cb82066abc05a'
        or expected['effects']!=[['report.json','file',0o644,544,'586138dd0be4dc319e69c4668871c608116390d47c4c02ed22b7588d5e2c9361']]):
        raise ValueError('Retained original small oracle identity mismatch')
    return expected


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
    fixture=root/'startup-fixture';fixture.mkdir(mode=0o700);private=fixture/'small.fa'
    source=root/'source/data/small.fa'
    if previous.sha(source)!=transform.FIXTURE_SHA256:raise RuntimeError('Frozen small input identity changed')
    shutil.copyfile(source,private);private.chmod(0o600)
    if previous.sha(private)!=transform.FIXTURE_SHA256 or private.stat().st_ino==source.stat().st_ino:raise RuntimeError('Private small fixture is not a distinct correct copy')
    expected=oracle(json.loads((root/'contract.json').read_text()));(root/'startup-oracle.json').write_text(json.dumps(expected,indent=2)+'\n')
    cc=shutil.which('cc');proof=json.loads((root/'compiler-preflight.json').read_text());rust=Path(proof['selected_compiler'])
    if not proof['passed'] or not rust.is_absolute() or not rust.is_file() or not os.access(rust,os.X_OK):raise RuntimeError('Pinned Rust preflight missing')
    original_build=['rustc','--edition=2021','-C','opt-level=3','-C','debug-assertions=no','{candidate}/main.rs','-o','{build}/fasta']
    if json.loads((root/'contract.json').read_text())['build']!=original_build:raise RuntimeError('Original Rust build flags changed')
    commands=[[cc,'--version'],[cc,'-O2','-std=c11','-Wall','-Wextra','-Werror','-c',str(root/'startup_marks.c'),'-o',str(root/'startup_marks.o')],
        [str(rust),'--edition=2021','-C','opt-level=3','-C','debug-assertions=no',str(directory/'main.rs'),'-o',str(root/'startup-fasta'),'-C','link-arg='+str(root/'startup_marks.o')],
        ['readelf','-h',str(root/'startup-fasta')],['readelf','-l',str(root/'startup-fasta')],['readelf','-d',str(root/'startup-fasta')]]
    records=[]
    for command in commands:
        try:
            result=subprocess.run(command,env=environment,capture_output=True,text=True,timeout=45)
            record={'argv':command,'returncode':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
        except subprocess.TimeoutExpired as error:
            def text(value):return value.decode(errors='replace') if isinstance(value,bytes) else (value or '')
            records.append({'argv':command,'timeout':True,'stdout':text(error.stdout),'stderr':text(error.stderr)})
            (root/'startup-build.json').write_text(json.dumps(records,indent=2)+'\n');raise RuntimeError('Startup diagnostic build timed out') from error
        records.append(record);(root/'startup-build.json').write_text(json.dumps(records,indent=2)+'\n')
        if result.returncode:raise RuntimeError('Startup diagnostic build/inspection failed')
    elf=previous.elf_identity(records[-3]['stdout'],records[-2]['stdout'],records[-1]['stdout'])
    interpreter=Path(elf['interpreter']);elf.update(interpreter_realpath=str(interpreter.resolve()),interpreter_sha256=previous.sha(interpreter))
    names=FILES+('startup-source/original.rs','startup-source/main.rs','startup-transform.json','startup-fixture/small.fa','startup-oracle.json','startup_marks.o','startup-fasta','startup-build.json','compiler-preflight.json','python-first-setup.json')
    files=dict(manifest['diagnostic_files']);files.update({name:previous.sha(root/name) for name in names})
    new=dict(manifest,diagnostic_files=files,startup_elf=elf,rust_compiler=str(rust),rust_compiler_sha256=previous.sha(rust),
        original_contract_sha256=previous.sha(root/'contract.json'),oracle_case='small',fixture=str(private),
        trace_schema={'v':1,'mark_fields':['wall_ns','user_sec','user_usec','system_sec','system_usec','minor_faults','major_faults','block_inputs','block_outputs','voluntary_switches','involuntary_switches']},
        previous_manifest_sha256=previous.sha(root/'python-first-setup.json'))
    (root/'startup-series-setup.json').write_text(json.dumps(new,indent=2)+'\n');return new
