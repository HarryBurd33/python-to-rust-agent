"""Reversible exact-once markers on a hash-verified diagnostic Rust copy only."""
import hashlib

SOURCE_SHA256='d228a75bab0a3737dac12fd93613bc323df0b66f82b78e2d8ebadf46ccffe371'
FIXTURE_SHA256='63373e1d6e57db3f3097d6876ac5486c3aa533ad46840326a7e4db6ca23db5bb'
FIXTURE_SIZE=4890
PRELUDE='''unsafe extern "C" {
    fn startup_mark(index: i32) -> i32;
    fn startup_emit() -> i32;
}
fn diagnostic_mark(index: i32) {
    if unsafe { startup_mark(index) } != 0 { std::process::exit(125); }
}

'''


def transform(source):
    if hashlib.sha256(source.encode()).hexdigest()!=SOURCE_SHA256:raise ValueError('Frozen Rust source identity changed')
    pairs=[('const MAX_INPUT: u64',PRELUDE+'const MAX_INPUT: u64'),
        ('fn main() -> ExitCode {\n','fn main() -> ExitCode {\n    diagnostic_mark(0);\n'),
        ('    let output = path_object(&args.output);\n','    let output = path_object(&args.output);\n    diagnostic_mark(1);\n'),
        ('    let raw = fs::read(input).map_err(|error| Failure::file(error, Some(input)))?;\n',
         '    let raw = fs::read(input).map_err(|error| Failure::file(error, Some(input)))?;\n    std::hint::black_box(&raw);\n    diagnostic_mark(2);\n'),
        ('    let digest = sha256(&raw);\n','    let digest = sha256(&raw);\n    std::hint::black_box((&records, &digest));\n    diagnostic_mark(3);\n'),
        ('    let result = run(&input, &output, args.force).and_then(|()| {\n','    let result = run(&input, &output, args.force).and_then(|()| {\n        diagnostic_mark(4);\n'),
        ('        Ok(()) => ExitCode::SUCCESS,\n','        Ok(()) => {\n            diagnostic_mark(5);\n            if unsafe { startup_emit() } == 0 { ExitCode::SUCCESS } else { ExitCode::from(125) }\n        },\n')]
    derived=source
    for anchor,replacement in pairs:
        if derived.count(anchor)!=1:raise ValueError('Rust anchor is not exact-once')
        derived=derived.replace(anchor,replacement,1)
    restored=derived
    for anchor,replacement in reversed(pairs):
        if restored.count(replacement)!=1:raise ValueError('Rust reversal anchor is not exact-once')
        restored=restored.replace(replacement,anchor,1)
    if restored!=source:raise ValueError('Rust transform is not byte-reversible')
    return derived,[{'anchor':a,'replacement':b} for a,b in pairs]
