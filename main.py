import os
import json
import uuid
from datetime import datetime, date, timedelta
from typing import List, Dict, Optional

import gspread
import requests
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

LINE_CHANNEL_ACCESS_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
LINE_TO_USER_ID = os.getenv("LINE_TO_USER_ID")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = [
    "id",
    "title",
    "content",
    "due_date",
    "importance",
    "created_at",
    "updated_at",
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
            cols=7,
        )
        worksheet.append_row(HEADERS)

    ensure_headers(worksheet)
    return worksheet


def ensure_headers(worksheet):
    current_headers = worksheet.row_values(1)

    if current_headers == HEADERS:
        return

    worksheet.update("A1:G1", [HEADERS])


def get_all_todos() -> List[Dict]:
    sheet = get_sheet()
    records = sheet.get_all_records()

    todos = []

    for index, record in enumerate(records, start=2):
        record["row_number"] = index

        if "importance" not in record or not record["importance"]:
            record["importance"] = "中"

        todos.append(record)

    return todos


def sort_todos(todos: List[Dict], sort: str) -> List[Dict]:
    importance_order = {
        "高": 1,
        "中": 2,
        "低": 3,
    }

    if sort == "due_date":
        return sorted(todos, key=lambda x: str(x.get("due_date", "")))

    if sort == "importance":
        return sorted(
            todos,
            key=lambda x: importance_order.get(str(x.get("importance", "中")), 2),
        )

    return sorted(todos, key=lambda x: str(x.get("created_at", "")), reverse=True)


def find_todo(todo_id: str) -> Optional[Dict]:
    todos = get_all_todos()

    for todo in todos:
        if str(todo.get("id")) == todo_id:
            return todo

    return None


def get_near_due_todos(days: int = 2) -> List[Dict]:
    todos = get_all_todos()
    today = date.today()
    limit_date = today + timedelta(days=days)

    near_due_todos = []

    for todo in todos:
        due_date_text = str(todo.get("due_date", ""))

        try:
            due_date = datetime.strptime(due_date_text, "%Y-%m-%d").date()
        except ValueError:
            continue

        if today <= due_date <= limit_date:
            near_due_todos.append(todo)

    return sort_todos(near_due_todos, "due_date")


def send_line_message(message: str):
    if not LINE_CHANNEL_ACCESS_TOKEN or not LINE_TO_USER_ID:
        raise RuntimeError("LINE通知用の環境変数が設定されていません")

    url = "https://api.line.me/v2/bot/message/push"

    headers = {
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    payload = {
        "to": LINE_TO_USER_ID,
        "messages": [
            {
                "type": "text",
                "text": message,
            }
        ],
    }

    response = requests.post(url, headers=headers, json=payload, timeout=10)

    if response.status_code >= 400:
        raise RuntimeError(f"LINE通知に失敗しました: {response.text}")


@app.get("/")
def index(request: Request, sort: str = "created_at", message: str = ""):
    todos = get_all_todos()
    todos = sort_todos(todos, sort)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "todos": todos,
            "sort": sort,
            "message": message,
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
    importance: str = Form(...),
):
    sheet = get_sheet()

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    todo_id = str(uuid.uuid4())

    sheet.append_row([
        todo_id,
        title,
        content,
        due_date,
        importance,
        now,
        now,
    ])

    return RedirectResponse(
        url="/?message=Todoを登録しました",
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
    importance: str = Form(...),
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
        f"B{row_number}:G{row_number}",
        [[
            title,
            content,
            due_date,
            importance,
            todo.get("created_at", ""),
            updated_at,
        ]],
    )

    return RedirectResponse(
        url="/?message=Todoを更新しました",
        status_code=303,
    )


@app.post("/notify")
def notify_near_due_todos():
    near_due_todos = get_near_due_todos(days=2)

    if not near_due_todos:
        message = "期限が近いTodoはありません。"
    else:
        lines = ["期限が近いTodoがあります。", ""]

        for todo in near_due_todos:
            lines.append(f"【{todo.get('title', '')}】")
            lines.append(f"期日：{todo.get('due_date', '')}")
            lines.append(f"重要度：{todo.get('importance', '中')}")
            lines.append("")

        message = "\n".join(lines)

    send_line_message(message)

    return RedirectResponse(
        url="/?message=LINE通知を送信しました",
        status_code=303,
    )