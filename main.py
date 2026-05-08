import os
import json
import uuid
from datetime import datetime
from typing import List, Dict, Optional

import gspread
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from google.oauth2.service_account import Credentials

load_dotenv()

app = FastAPI(title="Todo Sheets App")

templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

SHEET_ID = os.getenv("SHEET_ID")
SHEET_NAME = os.getenv("SHEET_NAME", "todos")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def get_gspread_client():
    credentials_json = os.getenv("GOOGLE_CREDENTIALS_JSON")

    if credentials_json:
        credentials_info = json.loads(credentials_json)

        credentials = Credentials.from_service_account_info(
            credentials_info,
            scopes=SCOPES,
        )
    else:
        credentials = Credentials.from_service_account_file(
            "credentials.json",
            scopes=SCOPES,
        )

    return gspread.authorize(credentials)


def get_sheet():
    if not SHEET_ID:
        raise RuntimeError("SHEET_ID が設定されていません")

    client = get_gspread_client()
    spreadsheet = client.open_by_key(SHEET_ID)

    try:
        worksheet = spreadsheet.worksheet(SHEET_NAME)

    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=SHEET_NAME,
            rows=1000,
            cols=6,
        )

        worksheet.append_row([
            "id",
            "title",
            "content",
            "due_date",
            "created_at",
            "updated_at",
        ])

    return worksheet


def get_all_todos() -> List[Dict]:
    sheet = get_sheet()
    records = sheet.get_all_records()

    todos = []

    for index, record in enumerate(records, start=2):
        record["row_number"] = index
        todos.append(record)

    return todos


def find_todo(todo_id: str) -> Optional[Dict]:
    todos = get_all_todos()

    for todo in todos:
        if str(todo.get("id")) == todo_id:
            return todo

    return None


@app.get("/")
def index(request: Request):
    todos = get_all_todos()

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "todos": todos,
        },
    )


@app.get("/new")
def new_todo(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="form.html",
        context={
            "mode": "new",
            "todo": None,
        },
    )


@app.post("/create")
def create_todo(
    title: str = Form(...),
    content: str = Form(...),
    due_date: str = Form(...),
):
    sheet = get_sheet()

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    todo_id = str(uuid.uuid4())

    sheet.append_row([
        todo_id,
        title,
        content,
        due_date,
        now,
        now,
    ])

    return RedirectResponse(
        url="/",
        status_code=303,
    )


@app.get("/edit/{todo_id}")
def edit_todo(request: Request, todo_id: str):
    todo = find_todo(todo_id)

    if not todo:
        raise HTTPException(
            status_code=404,
            detail="Todoが見つかりません",
        )

    return templates.TemplateResponse(
        request=request,
        name="form.html",
        context={
            "mode": "edit",
            "todo": todo,
        },
    )


@app.post("/update/{todo_id}")
def update_todo(
    todo_id: str,
    title: str = Form(...),
    content: str = Form(...),
    due_date: str = Form(...),
):
    todo = find_todo(todo_id)

    if not todo:
        raise HTTPException(
            status_code=404,
            detail="Todoが見つかりません",
        )

    sheet = get_sheet()

    row_number = todo["row_number"]

    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    sheet.update(
        f"B{row_number}:F{row_number}",
        [[
            title,
            content,
            due_date,
            todo.get("created_at", ""),
            updated_at,
        ]],
    )

    return RedirectResponse(
        url="/",
        status_code=303,
    )