"""iOS 与 Android 移动端分发、跨域（CORS）、PWA 资源及相机照片 EXIF 旋转矫正自动化测试。

用法：
    PYTHONPATH=. .venv/bin/python scripts/test_mobile_endpoints.py
"""
import asyncio
import io
import plistlib

import httpx
from PIL import Image

from backend.main import app
from backend.settings import ADMIN_PASSWORD, ADMIN_USER, UPLOAD_DIR


async def main():
    passed = 0

    def check(name: str, cond: bool, detail: str = ""):
        nonlocal passed
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))
        if not cond:
            raise AssertionError(f"测试未通过: {name} ({detail})")
        passed += 1

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://192.168.69.236:8090") as client:
        # 1. iOS Capacitor (capacitor://localhost) 与 Android Capacitor (http://localhost) 跨域预检
        for origin in ("capacitor://localhost", "http://localhost"):
            opt = await client.options(
                "/api/auth/login",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Authorization,Content-Type",
                },
            )
            check(
                f"cors_preflight_{origin.split(':')[0]}",
                opt.status_code == 200 and opt.headers.get("access-control-allow-origin") == "*",
                f"ACAO={opt.headers.get('access-control-allow-origin')}",
            )

        # 2. 移动端分发信息
        info_r = await client.get("/api/mobile/info")
        info_j = info_r.json()
        check(
            "mobile_info_ready",
            info_r.status_code == 200 and info_j["android_ready"] is True and info_j["android_size_mb"] > 3.0,
            str(info_j),
        )

        # 3. Android APK 安装包下载校验（检查 ZIP/APK PK 魔数与字节大小）
        apk_r = await client.get("/api/mobile/android.apk")
        check(
            "android_apk_download",
            apk_r.status_code == 200
            and apk_r.content[:2] == b"PK"
            and len(apk_r.content) > 3_000_000
            and "android.package-archive" in apk_r.headers.get("content-type", ""),
            f"bytes={len(apk_r.content)}",
        )

        # 4. iOS WebClip 描述文件 (.mobileconfig) 格式与内嵌高清图标校验
        mc_r = await client.get("/api/mobile/ios.mobileconfig?server_url=http://192.168.69.236:8090")
        plist_obj = plistlib.loads(mc_r.content)
        clip = plist_obj["PayloadContent"][0]
        check(
            "ios_mobileconfig_valid_plist",
            mc_r.status_code == 200
            and "x-apple-aspen-config" in mc_r.headers.get("content-type", "")
            and clip["PayloadType"] == "com.apple.webClip.managed"
            and clip["FullScreen"] is True
            and isinstance(clip.get("Icon"), bytes)
            and len(clip["Icon"]) > 5000,
            f"URL={clip['URL']}, icon_bytes={len(clip.get('Icon', b''))}",
        )

        # 5. iOS / PWA 静态清单与图标校验
        mf_r = await client.get("/manifest.webmanifest")
        ic_r = await client.get("/icons/apple-touch-icon.png")
        check("pwa_manifest_and_touch_icon", mf_r.status_code == 200 and ic_r.status_code == 200 and len(ic_r.content) > 5000)

        # 6. 模拟手机竖拍带 EXIF Orientation=6 (顺时针旋转90度) 的超大图上传矫正测试
        from backend.auth import ensure_admin
        from backend import db
        db.init_db()
        ensure_admin()
        tok = (await client.post("/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})).json()["token"]

        raw_im = Image.new("RGB", (2600, 1400), "#f8fafc")
        exif = raw_im.getexif()
        exif[0x0112] = 6  # Orientation = Rotate 90 CW -> 矫正后宽应小于高，且最大边不超过 2048
        buf = io.BytesIO()
        raw_im.save(buf, format="JPEG", exif=exif.tobytes())
        buf.seek(0)

        up_r = await client.post(
            "/api/files",
            headers={"Authorization": f"Bearer {tok}"},
            files={"file": ("iphone_camera_photo.jpg", buf.getvalue(), "image/jpeg")},
        )
        up_j = up_r.json()
        fid = up_j["id"]
        saved_files = [p for p in UPLOAD_DIR.glob(f"{fid}.*") if not p.name.endswith(".meta.json")]
        with Image.open(saved_files[0]) as fixed_im:
            w, h = fixed_im.size
        for p in UPLOAD_DIR.glob(f"{fid}*"):
            p.unlink(missing_ok=True)
        check("mobile_camera_exif_transpose_and_resize", w < h and h == 2048, f"normalized_size={w}x{h}")

    print(f"\n全部 {passed} 项 iOS & Android 移动端专项验证 100% 通过！")


if __name__ == "__main__":
    asyncio.run(main())
