import os
import uvicorn
from dotenv import load_dotenv
from legal_search.core.paths import SERVICE_ROOT


def main():
    load_dotenv(SERVICE_ROOT/'.env')
    uvicorn.run('legal_search.api:create_app',factory=True,host='127.0.0.1',port=int(os.getenv('LEGAL_SEARCH_PORT','4321')),reload=True,reload_dirs=[str(SERVICE_ROOT/'src')])


if __name__=='__main__':main()
