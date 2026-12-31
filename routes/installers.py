import hashlib
import os
import shutil

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

from client_helper import (
    delete_installer_meta,
    parse_version_from_filename,
    save_installer_meta,
    set_active_installer_config,
)
from config import UPLOAD_DIR

router = APIRouter()
# Router terpisah tanpa prefix /api agar POST /upload-update tetap di URL asal
root_router = APIRouter()


class SelectInstallerRequest(BaseModel):
    name: str
    version: str
    url: str
    sha256: str


class DeleteInstallerRequest(BaseModel):
    filename: str


@root_router.post("/upload-update")
async def upload_ota_update(request: Request, file: UploadFile = File(...)):
    filename = os.path.basename(file.filename or "")
    if not filename.endswith(".exe"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hanya file .exe yang diizinkan.",
        )

    file_path = os.path.join(UPLOAD_DIR, filename)

    try:
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal menyimpan file: {e}",
        )

    public_url = f"{request.base_url}downloads/{filename}"
    return {
        "status": "success",
        "filename": filename,
        "url": public_url,
    }


@router.post("/upload-installer-chunk")
async def upload_installer_chunk(
    chunk: UploadFile = File(...),
    filename: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    client_sha256: str = Form(...),
    start_date: str = Form(...),
):
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama file tidak valid.",
        )
    if ".." in start_date or "/" in start_date or "\\" in start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Parameter start_date tidak valid.",
        )
    if not filename.endswith(".exe") or not filename.startswith("WatchersAgent"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama file harus diawali dengan 'WatchersAgent' dan berekstensi .exe!",
        )

    temp_filename = f"chunk_{start_date}_{filename}"
    temp_filepath = os.path.join(UPLOAD_DIR, temp_filename)
    final_filepath = os.path.join(UPLOAD_DIR, filename)

    write_mode = "wb" if chunk_index == 0 else "ab"
    with open(temp_filepath, write_mode) as f:
        f.write(await chunk.read())

    if chunk_index == total_chunks - 1:
        sha256_hash = hashlib.sha256()
        with open(temp_filepath, "rb") as f:
            while content := f.read(1024 * 1024):
                sha256_hash.update(content)

        server_sha256 = sha256_hash.hexdigest().lower()
        if server_sha256 != client_sha256.lower():
            if os.path.exists(temp_filepath):
                os.remove(temp_filepath)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Integritas file gagal! Hash SHA-256 server tidak cocok dengan client.",
            )

        os.replace(temp_filepath, final_filepath)

        version = parse_version_from_filename(filename)
        file_url = f"/downloads/{filename}"

        await save_installer_meta(
            name=filename, version=version, url=file_url, sha256=server_sha256
        )

        return {
            "status": "success",
            "message": "Upload dan verifikasi SHA-256 selesai!",
            "data": {
                "name": filename,
                "version": version,
                "url": file_url,
                "sha256": server_sha256,
            },
        }

    return {"status": "chunk_received", "chunk_index": chunk_index}


@router.post("/select-installer")
async def select_installer(payload: SelectInstallerRequest):
    try:
        import main

        main.CURRENT_VERSION = payload.version
        main.CURRENT_SHA256 = payload.sha256
        main.CURRENT_URL_DOWNLOAD = payload.url

        set_active_installer_config(
            name=payload.name,
            version=payload.version,
            url=payload.url,
            sha256=payload.sha256,
        )

        return {
            "status": "success",
            "message": f"Versi v{payload.version} berhasil dipilih dan disiarkan!",
            "active_config": {
                "name": payload.name,
                "version": payload.version,
                "url": payload.url,
                "sha256": payload.sha256,
            },
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal memproses pemilihan versi: {str(e)}",
        )


@router.delete("/delete-installer")
async def delete_installer(payload: DeleteInstallerRequest):
    filename = payload.filename

    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama file tidak valid.",
        )

    file_path = os.path.join(UPLOAD_DIR, filename)

    await delete_installer_meta(filename)

    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Gagal menghapus file fisik: {str(e)}",
            )

    return {
        "status": "success",
        "message": f"Installer '{filename}' berhasil dihapus dari database dan server.",
    }