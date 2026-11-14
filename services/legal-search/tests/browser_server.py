import os
from pathlib import Path
import uvicorn
from legal_search.api import create_app
from legal_search.storage.repository import Repository
from tests.test_agent import TestProvider

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]/'.cache'/'browser'
    directory=Path(os.environ['AGENT_TEST_DIRECTORY']).resolve()
    if directory.parent!=root.resolve():raise RuntimeError('Invalid test directory')
    uvicorn.run(create_app(Repository(directory/'search.sqlite3'),TestProvider()),host='127.0.0.1',port=int(os.environ['LEGAL_SEARCH_PORT']),log_level='warning')
