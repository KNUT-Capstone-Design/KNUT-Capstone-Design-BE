import os
from getpass import getpass

import uvicorn

if __name__ == '__main__':
    if 'CAPSTONE_DB_PASSWORD' not in os.environ:
        os.environ['CAPSTONE_DB_PASSWORD'] = getpass('PostgreSQL password: ')
    uvicorn.run('main:app', host='127.0.0.1', port=int(os.getenv('PORT', '8000')))
