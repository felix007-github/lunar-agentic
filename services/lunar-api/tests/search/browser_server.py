import os
from pathlib import Path
import uvicorn
from lunar_api.search.api import create_app
from lunar_api.search.storage.repository import Repository
from tests.search.test_agent import TestProvider

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]/'.cache'/'browser'
    directory=Path(os.environ['AGENT_TEST_DIRECTORY']).resolve()
    if directory.parent!=root.resolve():raise RuntimeError('Invalid test directory')
    uvicorn.run(create_app(Repository(directory/'search.sqlite3'),TestProvider()),host='127.0.0.1',port=int(os.environ['LEGAL_SEARCH_PORT']),log_level='warning')
