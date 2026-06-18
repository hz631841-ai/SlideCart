import os
import glob
import json
import fnmatch
from pathlib import Path
from datetime import datetime
import sqlite3
from pptx import Presentation

CONFIG_FILE = 'config.json'

def load_config():
    """读取配置文件"""
    config_path = Path(__file__).parent / CONFIG_FILE
    if not config_path.exists():
        print(f"Warning: Configuration file {CONFIG_FILE} not found.")
        return {}
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)

def is_excluded(filepath, exclude_patterns):
    """检查文件是否符合排除规则"""
    for pattern in exclude_patterns:
        # Check if the filename or the full path matches the pattern
        if fnmatch.fnmatch(os.path.basename(filepath), pattern) or fnmatch.fnmatch(filepath, pattern):
            return True
    return False

def scan_files(config):
    """
    1.1 文件扫描器
    - 递归扫描指定目录
    - 过滤 .pptx 和 .ppt 文件
    - 排除 ~$ 等临时文件
    - 返回文件基本信息列表
    """
    scan_dirs = config.get("scan_directories", [])
    exclude_patterns = config.get("exclude_patterns", ["~$*"])
    
    found_files = []
    
    for scan_dir in scan_dirs:
        if not os.path.exists(scan_dir):
            print(f"Directory not found: {scan_dir}")
            continue
            
        # 使用 glob 进行递归扫描
        for ext in ['*.pptx', '*.ppt']:
            search_pattern = os.path.join(scan_dir, '**', ext)
            for filepath in glob.iglob(search_pattern, recursive=True):
                path_obj = Path(filepath)
                
                # 排除临时文件和指定的排除模式
                if path_obj.name.startswith("~$") or is_excluded(filepath, exclude_patterns):
                    continue
                    
                try:
                    stat = path_obj.stat()
                    file_info = {
                        "path": str(path_obj.absolute()),
                        "filename": path_obj.name,
                        "file_size": stat.st_size,
                        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat()
                    }
                    found_files.append(file_info)
                except Exception as e:
                    print(f"Error reading file info for {filepath}: {e}")
                
    return found_files

def init_db(config):
    """初始化 SQLite 数据库和表结构"""
    db_path = config.get("db_path", "slide_cart.db")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # 建立 presentations 表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS presentations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT UNIQUE,
        filename TEXT,
        file_size INTEGER,
        modified_at TEXT,
        indexed_at TEXT,
        status TEXT DEFAULT 'pending'
    )
    ''')
    
    # 建立 slides 表
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS slides (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        presentation_id INTEGER,
        slide_index INTEGER,
        text_content TEXT,
        thumbnail_path TEXT,
        FOREIGN KEY (presentation_id) REFERENCES presentations (id)
    )
    ''')
    
    # 检查现有表是否有 thumbnail_path 列
    cursor.execute("PRAGMA table_info(slides)")
    columns = [col[1] for col in cursor.fetchall()]
    if "thumbnail_path" not in columns:
        cursor.execute("ALTER TABLE slides ADD COLUMN thumbnail_path TEXT")
    
    # 检查现有表是否有 status 列（兼容旧数据库）
    cursor.execute("PRAGMA table_info(presentations)")
    pres_columns = [col[1] for col in cursor.fetchall()]
    if "status" not in pres_columns:
        cursor.execute("ALTER TABLE presentations ADD COLUMN status TEXT DEFAULT 'pending'")
        # 旧数据全部标记为 published（它们是之前主动索引的）
        cursor.execute("UPDATE presentations SET status = 'published' WHERE status IS NULL OR status = 'pending'")
        
    conn.commit()
    return conn

def extract_text_from_slide(slide):
    """从单个幻灯片中提取所有文本"""
    text_runs = []
    for shape in slide.shapes:
        if not shape.has_text_frame:
            continue
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                if run.text.strip():
                    text_runs.append(run.text.strip())
    return " ".join(text_runs)

def extract_text_from_com_slide(slide):
    """从 COM 对象幻灯片中提取文本 (.ppt 格式)"""
    text_runs = []
    try:
        for shape in slide.Shapes:
            if shape.HasTextFrame:
                if shape.TextFrame.HasText:
                    text = shape.TextFrame.TextRange.Text
                    if text and text.strip():
                        text_runs.append(text.strip().replace('\r', ' ').replace('\n', ' '))
    except Exception as e:
        pass
    return " ".join(text_runs)

def extract_and_store_text(conn, files):
    """
    1.2 文本提取器 & 1.4 增量索引逻辑
    - 遍历文件列表
    - 检查数据库中是否已存在且未被修改
    - 如果不存在或已被修改，则提取每一页幻灯片的文本并更新数据库
    """
    cursor = conn.cursor()
    indexed_count = 0
    updated_count = 0
    
    powerpoint = None
    
    for file_info in files:
        filepath = file_info["path"]
        
        # 检查是否已经在数据库中
        cursor.execute("SELECT id, modified_at FROM presentations WHERE path = ?", (filepath,))
        row = cursor.fetchone()
        
        is_update = False
        if row:
            presentation_id = row[0]
            db_modified_at = row[1]
            
            # 比较修改时间
            if db_modified_at == file_info["modified_at"]:
                # 文件未修改，跳过
                continue
            else:
                is_update = True
                
        if is_update:
            print(f"检测到文件更新，正在重新提取文本: {file_info['filename']}...")
        else:
            print(f"正在提取文本: {file_info['filename']}...")
            
        try:
            slide_texts = []
            if filepath.lower().endswith('.pptx'):
                prs = Presentation(filepath)
                for slide in prs.slides:
                    slide_texts.append(extract_text_from_slide(slide))
            else:
                if powerpoint is None:
                    import win32com.client
                    import pythoncom
                    pythoncom.CoInitialize()
                    powerpoint = win32com.client.Dispatch("PowerPoint.Application")
                
                prs_com = powerpoint.Presentations.Open(filepath, WithWindow=False)
                try:
                    for slide in prs_com.Slides:
                        slide_texts.append(extract_text_from_com_slide(slide))
                finally:
                    prs_com.Close()
            
            if is_update:
                # 更新 presentations 表
                cursor.execute('''
                    UPDATE presentations 
                    SET file_size = ?, modified_at = ?, indexed_at = ?
                    WHERE id = ?
                ''', (file_info["file_size"], file_info["modified_at"], datetime.now().isoformat(), presentation_id))
                
                # 删除原有的 slides 记录
                cursor.execute("DELETE FROM slides WHERE presentation_id = ?", (presentation_id,))
            else:
                # 插入 presentations 表（默认 pending 状态，需管理员审核上架）
                cursor.execute('''
                    INSERT INTO presentations (path, filename, file_size, modified_at, indexed_at, status)
                    VALUES (?, ?, ?, ?, ?, 'pending')
                ''', (filepath, file_info["filename"], file_info["file_size"], file_info["modified_at"], datetime.now().isoformat()))
                presentation_id = cursor.lastrowid
            
            # 遍历每一页并插入
            for i, text_content in enumerate(slide_texts):
                cursor.execute('''
                    INSERT INTO slides (presentation_id, slide_index, text_content)
                    VALUES (?, ?, ?)
                ''', (presentation_id, i + 1, text_content))
            
            conn.commit()
            if is_update:
                updated_count += 1
                print(f"成功更新数据库: {file_info['filename']} (共 {len(slide_texts)} 页)")
            else:
                indexed_count += 1
                print(f"成功存入数据库: {file_info['filename']} (共 {len(slide_texts)} 页)")
            
        except Exception as e:
            print(f"解析出错 {filepath}: {e}")
            
    if powerpoint is not None:
        try:
            powerpoint.Quit()
        except:
            pass
            
    return indexed_count, updated_count

def cleanup_database(conn):
    """清理已经不存在的文件的记录 (1.4 增量索引逻辑)"""
    cursor = conn.cursor()
    cursor.execute("SELECT id, path FROM presentations")
    rows = cursor.fetchall()
    deleted_count = 0
    
    for row in rows:
        pres_id, filepath = row
        if not os.path.exists(filepath):
            print(f"文件已丢失，正在清理索引: {os.path.basename(filepath)}")
            cursor.execute("DELETE FROM slides WHERE presentation_id = ?", (pres_id,))
            cursor.execute("DELETE FROM presentations WHERE id = ?", (pres_id,))
            deleted_count += 1
            
    if deleted_count > 0:
        conn.commit()
        print(f"已清理 {deleted_count} 个失效的文档索引。")
        
    return deleted_count

def generate_thumbnails(conn, config):
    """
    1.3 缩略图生成器
    - 找出缺少缩略图的幻灯片
    - 使用 PowerPoint COM 导出
    - 存入指定的输出目录，并更新数据库
    """
    try:
        import win32com.client
    except ImportError:
        print("缺少 pywin32 库，请先执行 pip install pywin32")
        return 0
        
    cursor = conn.cursor()
    # 找出至少包含一个没有缩略图幻灯片的 presentation
    # 不限制 status，确保首次 indexer 运行即可为所有 PPT 生成缩略图
    # （未上架的 PPT 不会出现在搜索结果中，但缩略图预先生成好，上架后立刻可用）
    cursor.execute('''
        SELECT DISTINCT p.id, p.path 
        FROM presentations p
        JOIN slides s ON p.id = s.presentation_id
        WHERE (s.thumbnail_path IS NULL OR s.thumbnail_path = '')
    ''')
    presentations_to_process = cursor.fetchall()

    if not presentations_to_process:
        print("没有需要生成缩略图的幻灯片。")
        return 0

    output_dir = Path(config.get("output_directory", "output"))
    thumb_dir = output_dir / "thumbnails"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    
    thumb_width, thumb_height = config.get("thumbnail_size", [960, 540])
    
    print("正在启动 PowerPoint 应用程序...")
    try:
        powerpoint = win32com.client.Dispatch("PowerPoint.Application")
    except Exception as e:
        print(f"无法启动 PowerPoint 应用程序: {e}")
        return 0
        
    processed_slides_count = 0
    
    for pres_id, pres_path in presentations_to_process:
        print(f"正在为文件生成缩略图: {os.path.basename(pres_path)}")
        try:
            # 打开演示文稿 (设置为 True 并最小化以确保能够渲染缩略图)
            presentation = powerpoint.Presentations.Open(pres_path, WithWindow=True)
            try:
                powerpoint.WindowState = 2 # 最小化
            except:
                pass
            
            # 获取该演示文稿中所有未生成缩略图的幻灯片
            cursor.execute('''
                SELECT id, slide_index 
                FROM slides 
                WHERE presentation_id = ? AND (thumbnail_path IS NULL OR thumbnail_path = '')
            ''', (pres_id,))
            slides_to_process = cursor.fetchall()
            
            for slide_id, slide_index in slides_to_process:
                try:
                    # 文件名格式：{pres_id}_{slide_index}.jpg
                    thumb_filename = f"{pres_id}_{slide_index}.jpg"
                    thumb_path = thumb_dir / thumb_filename
                    
                    # PowerPoint VBA 中 slides 集合是 1-indexed
                    slide = presentation.Slides(slide_index)
                    
                    # 导出图片
                    slide.Export(str(thumb_path.absolute()), "JPG", thumb_width, thumb_height)
                    
                    # 更新数据库
                    cursor.execute('''
                        UPDATE slides SET thumbnail_path = ? WHERE id = ?
                    ''', (str(thumb_path.absolute()), slide_id))
                    
                    processed_slides_count += 1
                except Exception as slide_e:
                    print(f"为 {pres_path} 第 {slide_index} 页生成缩略图失败: {slide_e}")
                    # 标记为 ERROR 防止无限重试
                    cursor.execute('''
                        UPDATE slides SET thumbnail_path = 'ERROR' WHERE id = ?
                    ''', (slide_id,))
                
            presentation.Close()
            conn.commit()
            
        except Exception as e:
            print(f"为 {pres_path} 生成缩略图时出错: {e}")
            try:
                presentation.Close()
            except:
                pass
            
    # 不强制关闭 PowerPoint，以免影响用户正在编辑的文档
    return processed_slides_count

if __name__ == '__main__':
    print(">>> 开始执行 1.1 文件扫描器...")
    config = load_config()
    files = scan_files(config)
    
    print(f"扫描完成，共发现 {len(files)} 个有效 PPTX 文件。")
    if files:
        print("样例文件：")
        for f in files[:5]:
            print(f" - {f['filename']} ({f['file_size']} bytes)")
        if len(files) > 5:
            print(f" ... 以及另外 {len(files) - 5} 个文件")

    print("\n>>> 开始执行 1.2 文本提取器...")
    conn = init_db(config)
    
    # 清理失效索引
    cleanup_database(conn)
    
    indexed_count, updated_count = extract_and_store_text(conn, files)
    print(f"文本提取完成，本次新增 {indexed_count} 个，更新 {updated_count} 个 PPT 文件的索引。")
    
    print("\n>>> 开始执行 1.3 缩略图生成器...")
    thumb_count = generate_thumbnails(conn, config)
    print(f"缩略图生成完成，本次新增 {thumb_count} 张幻灯片缩略图。")
    
    conn.close()
