import time, sqlite3, os

db = os.environ["DB_PATH"]
print(f"Waiting for database at {db}...")
while not os.path.exists(db):
    try:
        sqlite3.connect(db).close()
        print("Database ready.")
        break
    except Exception:
        pass
    time.sleep(1)
