"""
Remote File Client - Backend Server (Part 1)
=============================================
A FastAPI server supporting Desktop and Web clients.

Features:
- JWT-based authentication
- File operations: Upload, Download, Delete, List
- Metadata storage with Variant 5 attributes (Name, Created, Modified, Uploader, Editor)
- Local "virtual drive" storage
"""

import os
import shutil
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Query, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import jwt

# =============================================================================
# CONFIGURATION
# =============================================================================

SECRET_KEY = "remote-file-client-secret-key-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours

# Virtual drive storage paths
STORAGE_DIR = Path("./virtual_drive")
METADATA_FILE = Path("./metadata.json")

# Variant 5: Supported file types
VARIANT_5_EXTENSIONS = {".js", ".png"}

# =============================================================================
# MODELS
# =============================================================================

class UserLogin(BaseModel):
    username: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class FileMetadata(BaseModel):
    """
    Variant 5 Attributes:
    - name: File name
    - created_date: When the file was first uploaded
    - modified_date: Last modification date
    - uploader: User who uploaded the file
    - editor: Last user who modified the file
    - extension: File extension for sorting/filtering
    - size: File size in bytes
    - checksum: MD5 hash for sync comparison
    """
    name: str
    created_date: str
    modified_date: str
    uploader: str
    editor: str
    extension: str
    size: int
    checksum: str

class FileListResponse(BaseModel):
    files: List[FileMetadata]
    total: int

class SyncInfo(BaseModel):
    """Response for sync endpoint - returns checksums for all files"""
    files: dict  # filename -> checksum mapping

# =============================================================================
# MOCK USER DATABASE (Replace with real DB in production)
# =============================================================================

USERS_DB = {
    "admin": {
        "password_hash": hashlib.sha256("admin123".encode()).hexdigest(),
        "full_name": "Administrator"
    },
    "user1": {
        "password_hash": hashlib.sha256("password1".encode()).hexdigest(),
        "full_name": "Test User 1"
    },
    "user2": {
        "password_hash": hashlib.sha256("password2".encode()).hexdigest(),
        "full_name": "Test User 2"
    }
}

# =============================================================================
# METADATA STORAGE
# =============================================================================

def load_metadata() -> dict:
    """Load file metadata from JSON file"""
    if METADATA_FILE.exists():
        with open(METADATA_FILE, "r") as f:
            return json.load(f)
    return {}

def save_metadata(metadata: dict):
    """Save file metadata to JSON file"""
    with open(METADATA_FILE, "w") as f:
        json.dump(metadata, f, indent=2)

def calculate_checksum(file_path: Path) -> str:
    """Calculate MD5 checksum for sync comparison"""
    hash_md5 = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(4096), b""):
            hash_md5.update(chunk)
    return hash_md5.hexdigest()

# =============================================================================
# JWT AUTHENTICATION
# =============================================================================

security = HTTPBearer()

def create_access_token(data: dict) -> str:
    """Create JWT access token"""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    """Verify JWT token and return username"""
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        return username
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

# =============================================================================
# APP INITIALIZATION
# =============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize storage directory on startup"""
    STORAGE_DIR.mkdir(exist_ok=True)
    if not METADATA_FILE.exists():
        save_metadata({})
    yield

app = FastAPI(
    title="Remote File Client Server",
    description="Variant 5: .js and .png file management with full metadata",
    version="1.0.0",
    lifespan=lifespan
)

# CORS for web client
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify exact origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =============================================================================
# AUTHENTICATION ENDPOINTS
# =============================================================================

@app.post("/auth/login", response_model=TokenResponse)
async def login(user: UserLogin):
    """
    Authenticate user and return JWT token.
    
    Test credentials:
    - admin / admin123
    - user1 / password1
    - user2 / password2
    """
    if user.username not in USERS_DB:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    stored_hash = USERS_DB[user.username]["password_hash"]
    provided_hash = hashlib.sha256(user.password.encode()).hexdigest()
    
    if stored_hash != provided_hash:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    token = create_access_token({"sub": user.username})
    return TokenResponse(access_token=token)

@app.get("/auth/verify")
async def verify_auth(username: str = Depends(verify_token)):
    """Verify token is valid and return user info"""
    return {"username": username, "full_name": USERS_DB[username]["full_name"]}

# =============================================================================
# FILE OPERATIONS ENDPOINTS
# =============================================================================

@app.get("/files", response_model=FileListResponse)
async def list_files(
    username: str = Depends(verify_token),
    filter_variant5: bool = Query(False, description="Variant 5: Show only .js and .png files"),
    sort_by: str = Query("name", description="Sort field: name, created_date, modified_date, extension"),
    sort_order: str = Query("asc", description="Sort order: asc or desc")
):
    """
    List all files with metadata.
    
    VARIANT 5 IMPLEMENTATION:
    - filter_variant5=true: Shows only .js and .png files
    - sort_by=extension: Sorts files by their extension
    """
    metadata = load_metadata()
    files = []
    
    for filename, meta in metadata.items():
        # Variant 5 Filter: Only show .js and .png if filter is enabled
        if filter_variant5:
            if meta["extension"].lower() not in VARIANT_5_EXTENSIONS:
                continue
        
        files.append(FileMetadata(**meta))
    
    # Variant 5 Sort: Sort by extension (ascending/descending)
    reverse = sort_order.lower() == "desc"
    if sort_by == "extension":
        files.sort(key=lambda x: x.extension.lower(), reverse=reverse)
    elif sort_by == "name":
        files.sort(key=lambda x: x.name.lower(), reverse=reverse)
    elif sort_by == "created_date":
        files.sort(key=lambda x: x.created_date, reverse=reverse)
    elif sort_by == "modified_date":
        files.sort(key=lambda x: x.modified_date, reverse=reverse)
    
    return FileListResponse(files=files, total=len(files))

@app.post("/files/upload")
async def upload_file(
    file: UploadFile = File(...),
    username: str = Depends(verify_token)
):
    """
    Upload a file to the virtual drive.
    
    VARIANT 5: Tracks uploader and editor attributes.
    """
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")
    
    # Get file extension
    extension = Path(file.filename).suffix.lower()
    
    # Save file to virtual drive
    file_path = STORAGE_DIR / file.filename
    
    # Read content and calculate checksum
    content = await file.read()
    checksum = hashlib.md5(content).hexdigest()
    
    # Write file
    with open(file_path, "wb") as f:
        f.write(content)
    
    # Update metadata
    metadata = load_metadata()
    now = datetime.now(timezone.utc).isoformat()
    
    if file.filename in metadata:
        # File exists - update it (editor changes, modified date updates)
        metadata[file.filename]["modified_date"] = now
        metadata[file.filename]["editor"] = username
        metadata[file.filename]["size"] = len(content)
        metadata[file.filename]["checksum"] = checksum
    else:
        # New file
        metadata[file.filename] = {
            "name": file.filename,
            "created_date": now,
            "modified_date": now,
            "uploader": username,
            "editor": username,
            "extension": extension,
            "size": len(content),
            "checksum": checksum
        }
    
    save_metadata(metadata)
    
    return {
        "message": "File uploaded successfully",
        "filename": file.filename,
        "size": len(content),
        "checksum": checksum
    }

@app.get("/files/download/{filename}")
async def download_file(
    filename: str,
    username: str = Depends(verify_token)
):
    """
    Download a file from the virtual drive.
    
    VARIANT 5: .js files return as text, .png files return as images.
    """
    file_path = STORAGE_DIR / filename
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    extension = Path(filename).suffix.lower()
    
    # Set appropriate media type for Variant 5 file types
    if extension == ".js":
        media_type = "application/javascript"
    elif extension == ".png":
        media_type = "image/png"
    else:
        media_type = "application/octet-stream"
    
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type=media_type
    )

@app.get("/files/preview/{filename}")
async def preview_file(
    filename: str,
    username: str = Depends(verify_token)
):
    """
    Get file content for preview.
    
    VARIANT 5 PREVIEW IMPLEMENTATION:
    - .js files: Returns source code as text
    - .png files: Returns base64 encoded image data
    """
    file_path = STORAGE_DIR / filename
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    extension = Path(filename).suffix.lower()
    
    if extension == ".js":
        # Return JavaScript source code
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return {
            "type": "text",
            "content": content,
            "filename": filename
        }
    elif extension == ".png":
        # Return base64 encoded image
        import base64
        with open(file_path, "rb") as f:
            content = base64.b64encode(f.read()).decode("utf-8")
        return {
            "type": "image",
            "content": f"data:image/png;base64,{content}",
            "filename": filename
        }
    else:
        raise HTTPException(
            status_code=400, 
            detail="Preview not supported for this file type (Variant 5: only .js and .png)"
        )

@app.delete("/files/{filename}")
async def delete_file(
    filename: str,
    username: str = Depends(verify_token)
):
    """Delete a file from the virtual drive"""
    file_path = STORAGE_DIR / filename
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    # Remove file
    os.remove(file_path)
    
    # Remove metadata
    metadata = load_metadata()
    if filename in metadata:
        del metadata[filename]
        save_metadata(metadata)
    
    return {"message": "File deleted successfully", "filename": filename}

# =============================================================================
# SYNCHRONIZATION ENDPOINTS (BONUS 2)
# =============================================================================

@app.get("/sync/info", response_model=SyncInfo)
async def get_sync_info(username: str = Depends(verify_token)):
    """
    BONUS 2: Get sync information for all files.
    
    Returns a dictionary of filename -> checksum for comparison
    with local files during synchronization.
    """
    metadata = load_metadata()
    sync_data = {}
    
    for filename, meta in metadata.items():
        sync_data[filename] = meta.get("checksum", "")
    
    return SyncInfo(files=sync_data)

@app.post("/sync/batch-upload")
async def batch_upload(
    files: List[UploadFile] = File(...),
    username: str = Depends(verify_token)
):
    """
    BONUS 2: Batch upload multiple files for sync.
    """
    results = []
    for file in files:
        try:
            if not file.filename:
                continue
            
            extension = Path(file.filename).suffix.lower()
            file_path = STORAGE_DIR / file.filename
            
            content = await file.read()
            checksum = hashlib.md5(content).hexdigest()
            
            with open(file_path, "wb") as f:
                f.write(content)
            
            metadata = load_metadata()
            now = datetime.now(timezone.utc).isoformat()
            
            if file.filename in metadata:
                metadata[file.filename]["modified_date"] = now
                metadata[file.filename]["editor"] = username
                metadata[file.filename]["size"] = len(content)
                metadata[file.filename]["checksum"] = checksum
            else:
                metadata[file.filename] = {
                    "name": file.filename,
                    "created_date": now,
                    "modified_date": now,
                    "uploader": username,
                    "editor": username,
                    "extension": extension,
                    "size": len(content),
                    "checksum": checksum
                }
            
            save_metadata(metadata)
            results.append({"filename": file.filename, "status": "success"})
        except Exception as e:
            results.append({"filename": file.filename, "status": "error", "error": str(e)})
    
    return {"results": results}

# =============================================================================
# HEALTH CHECK
# =============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "variant": 5, "supported_types": list(VARIANT_5_EXTENSIONS)}

# =============================================================================
# RUN SERVER
# =============================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)