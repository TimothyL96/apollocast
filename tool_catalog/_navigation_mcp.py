"""One approved, frozen navigation response. No IDE, project or credential access."""
import json
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tool_catalog.checks import digest
from tool_catalog.mcp import Session, serve_stdio

REF = 'navigation@1.0.0'


class NavigationSession(Session):
    def __init__(self, payload, audit):
        self.phase = 'new'
        self.payload = payload
        self.audit = audit
        self.used = False
        self.denied = False

    def tools(self):
        return {REF: dict(ref=REF, description='Read the approved navigation locations once.',
                          inputs=dict(type='object', properties={'sha256': dict(type='string')},
                                      required=['sha256'], additionalProperties=False))}

    def reject(self):
        if self.denied:
            return
        self.denied = True
        self.audit.write('denied\n')
        self.audit.flush()

    def call_result(self, ref, args):
        expected = digest(self.payload)
        if self.used or self.denied or ref != REF or args != {'sha256': expected}:
            self.reject()
            raise ValueError('Only one exact approved navigation input is permitted.')
        self.used = True
        self.audit.write(expected + '\n')
        self.audit.flush()
        return dict(content=[dict(type='text', text=json.dumps(self.payload['result']))], isError=False)


if __name__ == '__main__':
    os.environ.clear()
    root = Path(sys.argv[1])
    with (root / 'navigation.json').open(encoding='ascii') as stream:
        data = json.loads(stream.read(1024 * 1024))
    if digest(data) != sys.argv[2]:
        raise ValueError('Navigation payload changed.')
    with (root / 'navigation.audit').open('x', encoding='ascii') as log:
        serve_stdio(NavigationSession(data, log))
