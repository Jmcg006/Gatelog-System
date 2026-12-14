"""Add a staff account from the command line:  python manage_staff.py"""
import getpass
from gatelog.database import Database

if __name__ == "__main__":
    db = Database()
    try:
        db.add_staff(input("Full name: "), input("Username: "), getpass.getpass("Password (min 6): "))
        print("Staff account created.")
    except ValueError as e:
        print("Error:", e)
