"""Export the existing Python authority for browser admission; no model/runtime."""
import argparse
import hashlib
import json
from pathlib import Path
from . import contract


def document():
    root=Path(__file__).resolve().parents[2]
    paths=['bodycanvas/livecoding/contract.py','bodycanvas/soundscape/delta.py',
           'bodycanvas/instrument190/patch.py','bodycanvas/instrument190/features.py',
           'bodycanvas/instrument190/motion.py']
    decision=contract.schema({})
    return dict(format='bodycanvas.browser-contract/1',
                sourceSha256={p:hashlib.sha256((root/p).read_bytes()).hexdigest()for p in paths},
                decisionSchema=decision,editsSchema=decision['properties']['edits'],
                capabilities=contract.capabilities(),
                notationWhitespace=''.join(chr(i)for i in range(0x10000)if chr(i).isspace()))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();args.out.write_text(json.dumps(document(),indent=2,ensure_ascii=True)+'\n')
