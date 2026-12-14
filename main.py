"""Start GateLog (visitor + admin in one program):  python main.py"""
from gatelog.app import LogbookApp
from gatelog.database import Database

if __name__ == "__main__":
    db = Database()
    if db.ensure_default_staff():
        print("First run: created staff account  admin / admin123  (change it in Staff > Change my password)")
    LogbookApp(db).mainloop()
