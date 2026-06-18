import os
import sqlite3
import json
from pathlib import Path
from fastapi import FastAPI, Query, HTTPException, Header, Depends, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import uuid
import datetime
import threading
import shutil

export_lock = threading.Lock()

CONFIG_FILE = 'config.json'

def load_config():
    config_path = Path(__file__).parent / CONFIG_FILE
    if not config_path.exists():
        return {}
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)

config = load_config()
DB_PATH = config.get("db_path", "slide_cart.db")
OUTPUT_DIR = config.get("output_directory", "output")
THUMBNAILS_DIR = Path(OUTPUT_DIR) / "thumbnails"
EXPORTS_DIR = Path(OUTPUT_DIR) / "exports"
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
WHITELIST_FILE = Path(__file__).parent / 'whitelist.json'

def load_whitelist():
    if not WHITELIST_FILE.exists():
        return []
    with open(WHITELIST_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

app = FastAPI(title="SlideCart API", description="API for searching indexed PowerPoint slides.")

# Allow CORS for local frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static thumbnails
THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/thumbnails", StaticFiles(directory=str(THUMBNAILS_DIR)), name="thumbnails")

app.mount("/exports", StaticFiles(directory=str(EXPORTS_DIR)), name="exports")

def init_auth_tables():
    if not os.path.exists(DB_PATH):
        return
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT UNIQUE,
        device_token TEXT,
        device_fingerprint TEXT,
        registered_at TEXT
    )''')
    # 多设备 token 表：同一手机号可以在多个浏览器/IP 上登录
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS user_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        token TEXT UNIQUE,
        created_at TEXT,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )''')
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        action_type TEXT,
        action_details TEXT,
        created_at TEXT,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )''')
    # 尝试给旧表加 device_fingerprint 字段（已存在则忽略）
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN device_fingerprint TEXT")
    except Exception:
        pass
    
    # 迁移：给 presentations 表添加 status 字段（兼容旧数据库）
    try:
        cursor.execute("PRAGMA table_info(presentations)")
        pres_columns = [col[1] for col in cursor.fetchall()]
        if "status" not in pres_columns:
            cursor.execute("ALTER TABLE presentations ADD COLUMN status TEXT DEFAULT 'pending'")
            # 旧数据全部标记为 published
            cursor.execute("UPDATE presentations SET status = 'published' WHERE status IS NULL OR status = 'pending'")
    except Exception:
        pass
    
    conn.commit()
    conn.close()

# Run table init
init_auth_tables()

def get_db_connection():
    if not os.path.exists(DB_PATH):
        raise HTTPException(status_code=500, detail=f"Database {DB_PATH} not found. Please run indexer.py first.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# Auth verification dependency
def verify_token(x_token: str = Header(None)):
    if not x_token:
        raise HTTPException(status_code=401, detail="Missing auth token")
    
    conn = get_db_connection()
    cursor = conn.cursor()
    # 优先从多 token 表查找
    cursor.execute('''
        SELECT u.id, u.phone FROM user_tokens ut
        JOIN users u ON ut.user_id = u.id
        WHERE ut.token = ?
    ''', (x_token,))
    user = cursor.fetchone()
    
    if not user:
        # 兼容旧数据：从 users 表的 device_token 字段查找
        cursor.execute("SELECT id, phone FROM users WHERE device_token = ?", (x_token,))
        user = cursor.fetchone()
    
    conn.close()
    
    if not user:
        raise HTTPException(status_code=401, detail="Invalid token or device not bound")
    
    return {"user_id": user["id"], "phone": user["phone"]}

def log_user_action(user_id: int, action_type: str, details: Dict[str, Any]):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO logs (user_id, action_type, action_details, created_at)
        VALUES (?, ?, ?, ?)
    ''', (user_id, action_type, json.dumps(details, ensure_ascii=False), datetime.datetime.now().isoformat()))
    conn.commit()
    conn.close()

class SlideSource(BaseModel):
    presentation_id: int
    filename: str
    path: str
    slide_index: int
    slide_id: int

class SlideResult(BaseModel):
    slide_id: int
    presentation_id: int
    filename: str
    path: str
    slide_index: int
    text_snippet: str
    thumbnail_url: Optional[str]
    modified_at: str
    duplicate_count: int = 1
    sources: List[SlideSource] = []

class SearchResponse(BaseModel):
    total: int
    page: int
    limit: int
    results: List[SlideResult]

class AuthRequest(BaseModel):
    phone: str
    code: Optional[str] = None

class ExportRequest(BaseModel):
    slide_ids: List[int]

class PublishRequest(BaseModel):
    presentation_ids: List[int]

# 管理员权限检测：仅允许本机(localhost)访问
def is_local_request(request: Request) -> bool:
    client_host = request.client.host if request.client else ''
    # 允许各种本地回环地址格式（含 IPv4-mapped IPv6）
    local_hosts = ('127.0.0.1', '::1', 'localhost', '::ffff:127.0.0.1')
    return client_host in local_hosts or client_host.startswith('127.')

def verify_admin(request: Request):
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="管理功能仅限本机访问")
    return True

@app.post("/api/auth/request-code")
def request_code(req: AuthRequest):
    whitelist = load_whitelist()
    if req.phone not in whitelist:
        raise HTTPException(status_code=403, detail="该手机号不在允许访问的白名单内")
    return {"message": "验证码已发送 (模拟，请直接输入任意4位数即可登录)"}

@app.post("/api/auth/login")
def login(req: AuthRequest, x_token: Optional[str] = Header(None), x_device_fingerprint: Optional[str] = Header(None)):
    whitelist = load_whitelist()
    if req.phone not in whitelist:
        raise HTTPException(status_code=403, detail="该手机号不在允许访问的白名单内")
    
    if not req.code:
        raise HTTPException(status_code=400, detail="请输入验证码")
    
    if not x_device_fingerprint:
        raise HTTPException(status_code=400, detail="无法识别设备，请刷新页面后重试")
        
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, device_fingerprint FROM users WHERE phone = ?", (req.phone,))
    user = cursor.fetchone()
    
    # 为当前浏览器生成一个新 token
    new_token = str(uuid.uuid4())
    
    if not user:
        # 首次登录：创建用户 + 绑定设备指纹
        cursor.execute("INSERT INTO users (phone, device_token, device_fingerprint, registered_at) VALUES (?, ?, ?, ?)", 
                      (req.phone, new_token, x_device_fingerprint, datetime.datetime.now().isoformat()))
        user_id = cursor.lastrowid
        cursor.execute("INSERT INTO user_tokens (user_id, token, created_at) VALUES (?, ?, ?)",
                      (user_id, new_token, datetime.datetime.now().isoformat()))
        conn.commit()
        conn.close()
        return {"token": new_token, "phone": req.phone, "message": "注册成功，设备已绑定"}
    else:
        user_id = user['id']
        bound_fp = user['device_fingerprint']
        
        # 检查设备指纹是否匹配
        if bound_fp and bound_fp != x_device_fingerprint:
            # 指纹不匹配，拒绝登录
            conn.close()
            raise HTTPException(status_code=403, detail="该手机号已绑定其他设备，请联系管理员解绑")
        
        # 指纹匹配（或旧用户无指纹），允许登录
        if not bound_fp:
            # 旧用户补录指纹
            cursor.execute("UPDATE users SET device_fingerprint = ? WHERE id = ?", (x_device_fingerprint, user_id))
        
        # 检查当前浏览器是否已有有效 token
        if x_token:
            cursor.execute("SELECT token FROM user_tokens WHERE user_id = ? AND token = ?", (user_id, x_token))
            existing = cursor.fetchone()
            if existing:
                conn.commit()
                conn.close()
                return {"token": x_token, "phone": req.phone, "message": "登录成功"}
        
        # 同一设备但清了缓存，新增 token
        cursor.execute("INSERT INTO user_tokens (user_id, token, created_at) VALUES (?, ?, ?)",
                      (user_id, new_token, datetime.datetime.now().isoformat()))
        conn.commit()
        conn.close()
        return {"token": new_token, "phone": req.phone, "message": "登录成功"}

@app.get("/api/search", response_model=SearchResponse)
def search_slides(
    q: str = Query(..., min_length=1, description="Search keyword"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    user: dict = Depends(verify_token)
):
    # Log the search
    log_user_action(user["user_id"], "search", {"query": q, "page": page})
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    import re
    offset = (page - 1) * limit
    
    parts = q.split()
    if len(parts) > 1:
        keywords = parts
    else:
        keywords = re.findall(r'[a-zA-Z0-9]+|[^a-zA-Z0-9\s]+', q)
        if not keywords:
            keywords = [q]

    where_clauses = []
    params = []
    for kw in keywords:
        where_clauses.append("(s.text_content LIKE ? OR p.filename LIKE ?)")
        params.extend([f"%{kw}%", f"%{kw}%"])
    where_sql = " AND ".join(where_clauses)
    
    # 归一化文本用于跨PPT分组：去空格/换行/制表符 + 小写化
    # 这样不同PPT中视觉相同的页面（文本提取有微小差异）也能被正确分组
    normalize_expr = """CASE 
        WHEN length(TRIM(COALESCE(s.text_content,''))) > 5 
        THEN REPLACE(REPLACE(REPLACE(REPLACE(LOWER(TRIM(s.text_content)), ' ', ''), char(10), ''), char(13), ''), char(9), '')
        ELSE cast(s.id as text) 
    END"""
    
    # Query for total count using grouping
    cursor.execute(f'''
        SELECT COUNT(*) as cnt FROM (
            SELECT 1
            FROM slides s
            JOIN presentations p ON s.presentation_id = p.id
            WHERE {where_sql} AND p.status = 'published'
            GROUP BY {normalize_expr}
        )
    ''', tuple(params))
    total = cursor.fetchone()['cnt']
    
    # Query for paginated results
    q_params = params.copy()
    q_params.extend([limit, offset])
    cursor.execute(f'''
        SELECT 
            MIN(s.id) as slide_id, 
            MIN(p.id) as presentation_id, 
            MIN(p.filename) as filename, 
            MIN(p.path) as path,
            MIN(s.slide_index) as slide_index, 
            s.text_content, 
            MIN(s.thumbnail_path) as thumbnail_path, 
            MAX(p.modified_at) as modified_at,
            COUNT(s.id) as duplicate_count,
            GROUP_CONCAT(p.id || '|' || p.filename || '|' || p.path || '|' || s.slide_index || '|' || s.id, '||') as sources_raw
        FROM slides s
        JOIN presentations p ON s.presentation_id = p.id
        WHERE {where_sql} AND p.status = 'published'
        GROUP BY {normalize_expr}
        ORDER BY MAX(p.modified_at) DESC, MIN(s.slide_index) ASC
        LIMIT ? OFFSET ?
    ''', tuple(q_params))
    
    rows = cursor.fetchall()
    results = []
    for row in rows:
        # Extract a snippet (max 200 chars around the keyword if found in text_content)
        text_content = row['text_content'] or ""
        lower_text = text_content.lower()
        lower_q = q.lower()
        idx = lower_text.find(lower_q)
        
        if idx != -1:
            start = max(0, idx - 50)
            end = min(len(text_content), idx + len(q) + 150)
            snippet = text_content[start:end]
            if start > 0:
                snippet = "..." + snippet
            if end < len(text_content):
                snippet = snippet + "..."
        else:
            # Keyword was in filename
            snippet = text_content[:200] + ("..." if len(text_content) > 200 else "")
            
        # Construct thumbnail URL
        thumb_url = None
        if row['thumbnail_path'] and row['thumbnail_path'] != 'ERROR':
            thumb_filename = os.path.basename(row['thumbnail_path'])
            thumb_url = f"/thumbnails/{thumb_filename}"
            
        # Parse sources
        sources_list = []
        if row['sources_raw']:
            for src_str in row['sources_raw'].split('||'):
                parts = src_str.split('|')
                if len(parts) == 5:
                    sources_list.append(SlideSource(
                        presentation_id=int(parts[0]),
                        filename=parts[1],
                        path=parts[2],
                        slide_index=int(parts[3]),
                        slide_id=int(parts[4])
                    ))
            
        results.append(SlideResult(
            slide_id=row['slide_id'],
            presentation_id=row['presentation_id'],
            filename=row['filename'],
            path=row['path'],
            slide_index=row['slide_index'],
            text_snippet=snippet,
            thumbnail_url=thumb_url,
            modified_at=row['modified_at'],
            duplicate_count=row['duplicate_count'],
            sources=sources_list
        ))
        
    conn.close()
    
    return SearchResponse(
        total=total,
        page=page,
        limit=limit,
        results=results
    )

@app.get("/api/presentation/{presentation_id}/slides")
def get_presentation_slides(presentation_id: int, user: dict = Depends(verify_token)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT s.id as slide_id, p.filename, s.slide_index, s.thumbnail_path
        FROM slides s
        JOIN presentations p ON s.presentation_id = p.id
        WHERE p.id = ? AND p.status = 'published'
        ORDER BY s.slide_index ASC
    ''', (presentation_id,))
    rows = cursor.fetchall()
    conn.close()
    
    results = []
    for row in rows:
        thumb_url = None
        if row['thumbnail_path'] and row['thumbnail_path'] != 'ERROR':
            thumb_filename = os.path.basename(row['thumbnail_path'])
            thumb_url = f"/thumbnails/{thumb_filename}"
            
        results.append({
            "slide_id": row['slide_id'],
            "filename": row['filename'],
            "slide_index": row['slide_index'],
            "thumbnail_url": thumb_url
        })
        
    return {"slides": results}

@app.post("/api/export")
def export_slides(req: ExportRequest, user: dict = Depends(verify_token)):
    # Log the export action with slide IDs
    log_user_action(user["user_id"], "export", {"slide_ids": req.slide_ids})
    
    if not req.slide_ids:
        raise HTTPException(status_code=400, detail="未选择任何页面")
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # 按照请求中的幻灯片顺序拉取数据
    slide_infos = []
    for sid in req.slide_ids:
        cursor.execute('''
            SELECT p.path, s.slide_index 
            FROM slides s
            JOIN presentations p ON s.presentation_id = p.id
            WHERE s.id = ?
        ''', (sid,))
        row = cursor.fetchone()
        if row:
            slide_infos.append({"path": row["path"], "slide_index": row["slide_index"]})
            
    conn.close()
    
    if not slide_infos:
        raise HTTPException(status_code=404, detail="未找到对应的幻灯片记录")
        
    if not export_lock.acquire(timeout=120):
        raise HTTPException(status_code=429, detail="服务器正忙于处理另一个导出任务，排队超时，请稍后再试")
        
    import uuid
    import datetime
    import os
    try:
        try:
            import win32com.client
            import pythoncom
        except ImportError:
            raise HTTPException(status_code=500, detail="服务器缺少 pywin32 库，无法进行强保真合并")
        
        # 必须初始化COM，以避免 FastAPI 异步线程引发的 COM 调用异常
        pythoncom.CoInitialize()
        try:
            powerpoint = win32com.client.Dispatch("PowerPoint.Application")
            
            # 禁用警告弹窗，防止文件损坏或链接更新提示阻塞进程
            try:
                powerpoint.DisplayAlerts = 1 # ppAlertsNone
            except Exception:
                pass

            target_prs = powerpoint.Presentations.Add(WithWindow=False)
            
            # 移除默认可能创建的空白页（若有）
            while target_prs.Slides.Count > 0:
                target_prs.Slides(1).Delete()
                
            successful_inserts = 0
            for info in slide_infos:
                abs_path = os.path.abspath(info["path"])
                slide_idx = info["slide_index"]
                
                try:
                    # InsertFromFile 参数：(FileName, Index, SlideStart, SlideEnd)
                    target_prs.Slides.InsertFromFile(abs_path, target_prs.Slides.Count, slide_idx, slide_idx)
                    successful_inserts += 1
                except Exception as e:
                    print(f"Skipping corrupted or unreadable slide {slide_idx} from {abs_path}: {e}")
                    
            if successful_inserts == 0:
                target_prs.Close()
                raise HTTPException(status_code=500, detail="所有选择的幻灯片均无法读取或源文件已损坏")
                
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            export_filename = f"merged_{timestamp}_{uuid.uuid4().hex[:6]}.pptx"
            export_path = EXPORTS_DIR / export_filename
            
            # 保存并关闭目标文档
            target_prs.SaveAs(str(export_path.absolute()))
            target_prs.Close()
            
            # 恢复警告弹窗
            try:
                powerpoint.DisplayAlerts = 2 # ppAlertsAll
            except Exception:
                pass
            
        except HTTPException:
            raise
        except Exception as e:
            print(f"Error merging slides with COM: {e}")
            raise HTTPException(status_code=500, detail=f"PPT合并失败: {str(e)}")
        finally:
            pythoncom.CoUninitialize()
            
    finally:
        export_lock.release()
    
    return {
        "message": "合并成功", 
        "download_url": f"/exports/{export_filename}"
    }

# ============ 管理接口 ============

@app.get("/api/admin/check")
def check_admin(request: Request):
    """检查当前用户是否是管理员（本机访问）"""
    return {"is_admin": is_local_request(request)}

@app.get("/api/admin/pending")
def get_pending_presentations(request: Request, user: dict = Depends(verify_token)):
    """获取所有待审核的 PPT 列表"""
    verify_admin(request)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT p.id, p.path, p.filename, p.file_size, p.modified_at, p.indexed_at,
               COUNT(s.id) as slide_count
        FROM presentations p
        LEFT JOIN slides s ON p.id = s.presentation_id
        WHERE p.status = 'pending'
        GROUP BY p.id
        ORDER BY p.indexed_at DESC
    ''')
    rows = cursor.fetchall()
    conn.close()
    
    results = []
    for row in rows:
        results.append({
            "id": row["id"],
            "path": row["path"],
            "filename": row["filename"],
            "file_size": row["file_size"],
            "modified_at": row["modified_at"],
            "indexed_at": row["indexed_at"],
            "slide_count": row["slide_count"]
        })
    return {"presentations": results, "total": len(results)}

@app.get("/api/admin/published")
def get_published_presentations(request: Request, user: dict = Depends(verify_token)):
    """获取所有已上架的 PPT 列表"""
    verify_admin(request)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT p.id, p.path, p.filename, p.file_size, p.modified_at, p.indexed_at,
               COUNT(s.id) as slide_count
        FROM presentations p
        LEFT JOIN slides s ON p.id = s.presentation_id
        WHERE p.status = 'published'
        GROUP BY p.id
        ORDER BY p.modified_at DESC
    ''')
    rows = cursor.fetchall()
    conn.close()
    
    results = []
    for row in rows:
        results.append({
            "id": row["id"],
            "path": row["path"],
            "filename": row["filename"],
            "file_size": row["file_size"],
            "modified_at": row["modified_at"],
            "indexed_at": row["indexed_at"],
            "slide_count": row["slide_count"]
        })
    return {"presentations": results, "total": len(results)}

@app.post("/api/admin/publish")
def publish_presentations(req: PublishRequest, request: Request, user: dict = Depends(verify_token)):
    """批量上架 PPT：status → published"""
    verify_admin(request)
    if not req.presentation_ids:
        raise HTTPException(status_code=400, detail="未选择任何文档")
    
    conn = get_db_connection()
    cursor = conn.cursor()
    placeholders = ','.join(['?'] * len(req.presentation_ids))
    cursor.execute(f'''
        UPDATE presentations SET status = 'published'
        WHERE id IN ({placeholders}) AND status = 'pending'
    ''', req.presentation_ids)
    affected = cursor.rowcount
    conn.commit()
    
    log_user_action(user["user_id"], "publish", {"presentation_ids": req.presentation_ids, "affected": affected})
    conn.close()
    
    # 上架后自动在后台触发缩略图生成（解决上架后缩略图为空的问题）
    if affected > 0:
        def _generate_thumbs_background():
            try:
                import subprocess
                import sys
                indexer_path = os.path.join(os.path.dirname(__file__), 'indexer.py')
                subprocess.Popen(
                    [sys.executable, indexer_path],
                    cwd=os.path.dirname(__file__),
                    creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == 'nt' else 0
                )
            except Exception as e:
                print(f"自动触发缩略图生成失败: {e}")
        
        bg_thread = threading.Thread(target=_generate_thumbs_background, daemon=True)
        bg_thread.start()
    
    return {"message": f"成功上架 {affected} 个文档，缩略图正在后台生成", "affected": affected}

@app.post("/api/admin/unpublish")
def unpublish_presentations(req: PublishRequest, request: Request, user: dict = Depends(verify_token)):
    """批量下架 PPT：删除数据库记录和缩略图，不删除原始文件"""
    verify_admin(request)
    if not req.presentation_ids:
        raise HTTPException(status_code=400, detail="未选择任何文档")
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    deleted_count = 0
    for pres_id in req.presentation_ids:
        # 先获取该 PPT 的所有缩略图路径
        cursor.execute('''
            SELECT thumbnail_path FROM slides 
            WHERE presentation_id = ? AND thumbnail_path IS NOT NULL AND thumbnail_path != '' AND thumbnail_path != 'ERROR'
        ''', (pres_id,))
        thumb_rows = cursor.fetchall()
        
        # 删除缩略图文件
        for thumb_row in thumb_rows:
            thumb_path = thumb_row["thumbnail_path"]
            if os.path.exists(thumb_path):
                try:
                    os.remove(thumb_path)
                except Exception as e:
                    print(f"删除缩略图失败: {thumb_path}: {e}")
        
        # 删除 slides 记录
        cursor.execute("DELETE FROM slides WHERE presentation_id = ?", (pres_id,))
        # 删除 presentations 记录
        cursor.execute("DELETE FROM presentations WHERE id = ?", (pres_id,))
        deleted_count += 1
    
    conn.commit()
    log_user_action(user["user_id"], "unpublish", {"presentation_ids": req.presentation_ids, "deleted": deleted_count})
    conn.close()
    
    return {"message": f"成功下架 {deleted_count} 个文档（原始文件已保留）", "deleted": deleted_count}

@app.post("/api/admin/scan")
def run_scan(request: Request, user: dict = Depends(verify_token)):
    """后台运行 indexer.py 进行文件扫描和更新"""
    verify_admin(request)
    log_user_action(user["user_id"], "scan", {})
    
    import subprocess
    import sys
    try:
        indexer_path = os.path.join(os.path.dirname(__file__), 'indexer.py')
        # Spawn the process in the background
        subprocess.Popen(
            [sys.executable, indexer_path],
            cwd=os.path.dirname(__file__),
            creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == 'nt' else 0
        )
        return {"message": "后台扫描已启动，将自动弹出扫描窗口，请在扫描完成后刷新列表"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"启动扫描任务失败: {e}")

# ============ 前端静态页面服务 ============
FRONTEND_DIR = Path(__file__).parent / "frontend"

@app.get("/")
def serve_index():
    """根路径返回前端首页"""
    return FileResponse(str(FRONTEND_DIR / "index.html"))

# 挂载前端静态资源（JS、CSS 等）—— 必须放在所有 API 路由之后
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR)), name="frontend")

if __name__ == "__main__":
    import uvicorn
    print("Starting SlideCart API server on http://localhost:8000")
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
