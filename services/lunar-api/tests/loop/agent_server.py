import os
from pathlib import Path
import uvicorn
from lunar_api.loop.api.application import create_app
from lunar_api.loop.storage.store import Store
from tests.loop.test_legal import LegalAI

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]/'.cache'/'agent-browser'
    directory=Path(os.environ['RSI_TEST_DIRECTORY']).resolve()
    if directory.parent!=root.resolve():raise RuntimeError('Invalid test directory')
    uvicorn.run(create_app(Store(directory),LegalAI()),host='127.0.0.1',port=int(os.environ['BACKEND_PORT']),log_level='warning')
