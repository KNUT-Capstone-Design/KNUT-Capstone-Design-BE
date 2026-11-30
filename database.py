import os

import psycopg


def connect_auth_db():
    return psycopg.connect(
        host=os.getenv('CAPSTONE_DB_HOST', '127.0.0.1'),
        port=int(os.getenv('CAPSTONE_DB_PORT', '5432')),
        dbname=os.getenv('CAPSTONE_DB_NAME', 'capstone_auth_dev'),
        user=os.getenv('CAPSTONE_DB_USER', 'postgres'),
        password=os.environ['CAPSTONE_DB_PASSWORD'],
        connect_timeout=3,
        options='-c statement_timeout=4500',
    )
