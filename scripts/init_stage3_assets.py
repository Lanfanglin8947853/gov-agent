"""初始化阶段三内置资源：
1. S3 政务数据分析研判数据集（CSV + Excel .xlsx + SQLite 数据库表）
   - hotline_12345: 2026年度12345政务便民热线工单统计（月度×区县×类别）
   - admin_penalty_2026: 2026年度各部门行政执法与行政处罚监督统计
   - tobacco_retail_gov: 2026年度烟草专卖零售许可与市场监管月度统计（对标梅州烟草报表场景）
2. S4 多模态政务材料识别审核样例图片（PNG）
   - food_permit_application.png: 《食品经营许可证》申请表（含漏填电话、健康证过期、未签章3处合规隐患）
   - business_license_sample.png: 《营业执照》核验件（含营业期限已届满隐患）
   - hotline_chart_snapshot.png: 政务热线六大诉求类别统计图图片

用法:
    PYTHONPATH=. .venv/bin/python scripts/init_stage3_assets.py
"""
import json
import random
import sqlite3
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DS_DIR = ROOT / "data" / "gov_datasets"
IMG_DIR = ROOT / "data" / "gov_samples"
DB_FILE = DS_DIR / "gov_data.db"


def load_font(size: int, bold: bool = False):
    candidates = (
        [
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "C:/Windows/Fonts/msyhbd.ttc",
            "C:/Windows/Fonts/simhei.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simsun.ttc",
        ]
    )
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_datasets() -> list[dict]:
    DS_DIR.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(2026)

    # 1. 12345 政务热线数据集
    districts = ["城中区", "高新区", "滨江区", "开发区", "南山区", "北辰区"]
    cats = ["市场监管", "城市管理", "劳动保障", "物业管理", "交通出行", "生态环境"]
    dist_w = {"城中区": 1.25, "高新区": 1.35, "滨江区": 1.0, "开发区": 1.15, "南山区": 0.85, "北辰区": 0.8}
    cat_base = {"市场监管": 95, "城市管理": 88, "劳动保障": 65, "物业管理": 78, "交通出行": 56, "生态环境": 48}
    cat_sat = {"市场监管": 0.93, "城市管理": 0.89, "劳动保障": 0.88, "物业管理": 0.81, "交通出行": 0.92, "生态环境": 0.90}

    rows_12345 = []
    for m in range(1, 13):
        ym = f"2026-{m:02d}"
        for d in districts:
            for c in cats:
                seasonal = 1.0
                if c in ("城市管理", "生态环境") and m in (7, 8):
                    seasonal = 1.38
                elif c == "劳动保障" and m in (11, 12):
                    seasonal = 1.55
                elif c == "市场监管" and m in (1, 2, 10):
                    seasonal = 1.25
                tickets = max(18, int(round(cat_base[c] * dist_w[d] * seasonal * rnd.uniform(0.92, 1.08))))
                on_time_rate = min(0.995, max(0.84, 0.955 - (0.04 if c == "物业管理" else 0.0) + rnd.uniform(-0.02, 0.02)))
                sat_rate = min(0.985, max(0.75, cat_sat[c] - (0.03 if d == "高新区" and c == "物业管理" else 0.0) + rnd.uniform(-0.025, 0.025)))
                rows_12345.append({
                    "month": ym,
                    "district": d,
                    "category": c,
                    "tickets": tickets,
                    "resolved_on_time": int(round(tickets * on_time_rate)),
                    "satisfied": int(round(tickets * sat_rate)),
                    "avg_handle_hours": round(28.0 + (16.0 if c == "物业管理" else 6.0 if c == "劳动保障" else 0.0) + rnd.uniform(-4.0, 5.0), 1),
                })
    df_12345 = pd.DataFrame(rows_12345)

    # 2. 行政执法与行政处罚年度监督统计
    df_penalty = pd.DataFrame([
        {"department": "市场监督管理局", "inspections": 4820, "penalties": 685, "minor_exempted": 198, "hearings": 26, "fine_amount_wan": 1426.5, "reconsideration_cases": 34, "revoked_or_changed": 2},
        {"department": "城市管理综合执法局", "inspections": 6150, "penalties": 940, "minor_exempted": 215, "hearings": 14, "fine_amount_wan": 612.8, "reconsideration_cases": 52, "revoked_or_changed": 9},
        {"department": "生态环境局", "inspections": 1960, "penalties": 186, "minor_exempted": 34, "hearings": 31, "fine_amount_wan": 2380.0, "reconsideration_cases": 18, "revoked_or_changed": 1},
        {"department": "交通运输局", "inspections": 5340, "penalties": 720, "minor_exempted": 164, "hearings": 19, "fine_amount_wan": 985.4, "reconsideration_cases": 29, "revoked_or_changed": 4},
        {"department": "应急管理局", "inspections": 2410, "penalties": 245, "minor_exempted": 41, "hearings": 22, "fine_amount_wan": 1650.2, "reconsideration_cases": 15, "revoked_or_changed": 1},
        {"department": "人力资源和社会保障局", "inspections": 1680, "penalties": 132, "minor_exempted": 39, "hearings": 9, "fine_amount_wan": 428.0, "reconsideration_cases": 14, "revoked_or_changed": 2},
        {"department": "卫生健康委员会", "inspections": 2190, "penalties": 164, "minor_exempted": 48, "hearings": 7, "fine_amount_wan": 315.6, "reconsideration_cases": 11, "revoked_or_changed": 1},
        {"department": "文化广电旅游体育局", "inspections": 1320, "penalties": 78, "minor_exempted": 25, "hearings": 4, "fine_amount_wan": 186.0, "reconsideration_cases": 6, "revoked_or_changed": 0},
    ])

    # 3. 烟草专卖零售许可与市场监管月度报表（对标梅州烟草政务报表场景）
    df_tobacco = pd.DataFrame([
        {"month": "2026-01", "new_permits": 86, "renewals": 214, "school_zone_rejections": 11, "inspections": 1420, "illegal_cases": 38, "fine_wan": 64.5, "avg_approval_days": 3.8, "online_rate_pct": 94.2},
        {"month": "2026-02", "new_permits": 62, "renewals": 168, "school_zone_rejections": 7,  "inspections": 1280, "illegal_cases": 29, "fine_wan": 51.2, "avg_approval_days": 3.7, "online_rate_pct": 94.8},
        {"month": "2026-03", "new_permits": 104,"renewals": 246, "school_zone_rejections": 14, "inspections": 1560, "illegal_cases": 33, "fine_wan": 58.0, "avg_approval_days": 3.5, "online_rate_pct": 95.4},
        {"month": "2026-04", "new_permits": 95, "renewals": 228, "school_zone_rejections": 12, "inspections": 1510, "illegal_cases": 27, "fine_wan": 46.8, "avg_approval_days": 3.4, "online_rate_pct": 95.9},
        {"month": "2026-05", "new_permits": 91, "renewals": 219, "school_zone_rejections": 10, "inspections": 1490, "illegal_cases": 25, "fine_wan": 43.6, "avg_approval_days": 3.3, "online_rate_pct": 96.3},
        {"month": "2026-06", "new_permits": 88, "renewals": 235, "school_zone_rejections": 15, "inspections": 1620, "illegal_cases": 31, "fine_wan": 54.0, "avg_approval_days": 3.2, "online_rate_pct": 96.8},
        {"month": "2026-07", "new_permits": 79, "renewals": 205, "school_zone_rejections": 9,  "inspections": 1580, "illegal_cases": 28, "fine_wan": 49.5, "avg_approval_days": 3.1, "online_rate_pct": 97.1},
        {"month": "2026-08", "new_permits": 84, "renewals": 212, "school_zone_rejections": 13, "inspections": 1640, "illegal_cases": 34, "fine_wan": 61.0, "avg_approval_days": 3.0, "online_rate_pct": 97.4},
        {"month": "2026-09", "new_permits": 112,"renewals": 258, "school_zone_rejections": 19, "inspections": 1820, "illegal_cases": 42, "fine_wan": 76.4, "avg_approval_days": 2.9, "online_rate_pct": 97.8},
        {"month": "2026-10", "new_permits": 98, "renewals": 231, "school_zone_rejections": 13, "inspections": 1690, "illegal_cases": 30, "fine_wan": 53.2, "avg_approval_days": 2.8, "online_rate_pct": 98.1},
        {"month": "2026-11", "new_permits": 93, "renewals": 240, "school_zone_rejections": 11, "inspections": 1710, "illegal_cases": 35, "fine_wan": 62.8, "avg_approval_days": 2.8, "online_rate_pct": 98.3},
        {"month": "2026-12", "new_permits": 108,"renewals": 274, "school_zone_rejections": 16, "inspections": 1890, "illegal_cases": 46, "fine_wan": 83.5, "avg_approval_days": 2.7, "online_rate_pct": 98.6},
    ])

    datasets = [
        ("hotline_12345", "某市2026年度12345政务便民热线工单统计", "包含12个月×6个区县×6类诉求共432条记录，含受理量、按期办结数、满意数、平均办结时长。", df_12345),
        ("admin_penalty_2026", "某市2026年度各部门行政执法与行政处罚统计", "包含8个主要执法部门的检查次数、处罚件数、首违不罚数、听证数、罚没金额、行政复议与纠错件数。", df_penalty),
        ("tobacco_retail_gov", "某市2026年度烟草专卖零售许可与市场监管月度统计", "对标烟草专卖政务报表：含新办/延续许可证、中小学周边禁入驳回数、巡查户次、查处案件、审批用时与网办率。", df_tobacco),
    ]

    if DB_FILE.exists():
        DB_FILE.unlink()
    conn = sqlite3.connect(DB_FILE)
    meta = []
    for table, title, desc, df in datasets:
        csv_p = DS_DIR / f"{table}.csv"
        xlsx_p = DS_DIR / f"{table}.xlsx"
        df.to_csv(csv_p, index=False, encoding="utf-8-sig")
        df.to_excel(xlsx_p, index=False)
        df.to_sql(table, conn, index=False, if_exists="replace")
        meta.append({
            "table": table,
            "title": title,
            "description": desc,
            "rows": len(df),
            "columns": list(df.columns),
            "csv": str(csv_p.relative_to(ROOT).as_posix()),
            "xlsx": str(xlsx_p.relative_to(ROOT).as_posix()),
        })
    conn.close()
    (DS_DIR / "manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def build_sample_images() -> list[dict]:
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    f_title = load_font(30, bold=True)
    f_sub = load_font(20, bold=True)
    f_body = load_font(19, bold=False)
    f_small = load_font(16, bold=False)

    # 样例 1：食品经营许可证申请表（含 3 处明显问题）
    img1 = Image.new("RGB", (920, 680), "#fdfcf9")
    d1 = ImageDraw.Draw(img1)
    d1.rectangle([28, 24, 892, 656], outline="#1e3a8a", width=3)
    d1.text((275, 42), "《食品经营许可证》新办申请表", fill="#1e3a8a", font=f_title)
    d1.text((62, 86), "受理编号：MZ-SP-20261210-039          申请日期：2026年12月10日", fill="#374151", font=f_small)

    rows = [
        ("经营者名称", "梅江区客都风味餐饮店", "主体业态", "餐饮服务经营者（中型餐馆）"),
        ("统一社会信用代码", "91441402MA58K9123K", "法定代表人/负责人", "陈志强"),
        ("联系电话", "（未填写）", "食品安全管理员", "林晓雯（考核合格）"),
        ("经营场所地址", "梅州市梅江区江南路128号首层", "经营面积", "185 平方米"),
        ("申请经营项目", "热食类食品制售、冷食类食品制售", "从业人员健康证有效期", "2025年11月30日"),
        ("设备设施清单", "已提交（消毒柜、留样冰箱齐全）", "申请人签字 / 盖章", "（空白，未签字未盖章）"),
    ]
    y = 122
    for k1, v1, k2, v2 in rows:
        d1.rectangle([56, y, 864, y + 76], outline="#6b7280", width=1)
        d1.line([210, y, 210, y + 76], fill="#6b7280", width=1)
        d1.line([460, y, 460, y + 76], fill="#6b7280", width=1)
        d1.line([640, y, 640, y + 76], fill="#6b7280", width=1)
        d1.text((68, y + 25), k1, fill="#111827", font=f_sub)
        c1 = "#b91c1c" if "未填写" in v1 else "#1f2937"
        d1.text((222, y + 25), v1, fill=c1, font=f_body)
        d1.text((470, y + 25), k2, fill="#111827", font=f_sub)
        c2 = "#b91c1c" if ("2025" in v2 or "空白" in v2) else "#1f2937"
        d1.text((650, y + 25), v2, fill=c2, font=f_body)
        y += 76
    d1.text((60, 605), "窗口初审提示：请核对必填联系方式、健康证明是否在有效期内、以及申请人签章是否齐全。", fill="#4b5563", font=f_small)
    p1 = IMG_DIR / "food_permit_application.png"
    img1.save(p1)

    # 样例 2：营业执照核验件（含营业期限过期问题）
    img2 = Image.new("RGB", (920, 620), "#fffdf5")
    d2 = ImageDraw.Draw(img2)
    d2.rectangle([24, 20, 896, 600], outline="#92400e", width=4)
    d2.rectangle([34, 30, 886, 590], outline="#d97706", width=1)
    d2.text((340, 48), "营 业 执 照", fill="#92400e", font=f_title)
    d2.text((395, 88), "（副 本 · 政务核验样张）", fill="#78350f", font=f_small)
    d2.text((70, 128), "统一社会信用代码：91441403MA56T7821X", fill="#111827", font=f_sub)

    fields = [
        ("名        称：", "广东嘉应智慧政务科技有限公司"),
        ("类        型：", "有限责任公司（自然人投资或控股）"),
        ("法定代表人：", "张明远"),
        ("注 册 资 本：", "人民币伍佰万元整"),
        ("成 立 日 期：", "2021年05月18日"),
        ("营 业 期 限：", "2021年05月18日 至 2026年05月17日"),
        ("住        所：", "梅州市梅县区高新技术产业园科创路9号3栋"),
        ("经 营 范 围：", "政务软件开发；信息系统集成服务；数据处理和存储支持服务。"),
    ]
    yy = 175
    for k, v in fields:
        d2.text((70, yy), k, fill="#374151", font=f_sub)
        d2.text((220, yy), v, fill="#111827", font=f_body)
        yy += 45
    d2.text((540, 540), "登记机关：梅州市市场监督管理局", fill="#374151", font=f_sub)
    p2 = IMG_DIR / "business_license_sample.png"
    img2.save(p2)

    # 样例 3：政务热线诉求类别统计图图片
    img3 = Image.new("RGB", (900, 560), "#ffffff")
    d3 = ImageDraw.Draw(img3)
    d3.rectangle([16, 16, 884, 544], outline="#cbd5e1", width=2)
    d3.text((220, 36), "2026年第三季度12345热线六大类诉求受理量统计图", fill="#0f172a", font=f_title)
    bars = [
        ("市场监管", 1420, "93.2%", "#2563eb"),
        ("城市管理", 1180, "88.5%", "#3b82f6"),
        ("物业管理", 960,  "80.4%", "#dc2626"),
        ("劳动保障", 890,  "87.9%", "#0284c7"),
        ("交通出行", 640,  "92.0%", "#0d9488"),
        ("生态环境", 410,  "90.1%", "#16a34a"),
    ]
    base_y = 450
    d3.line([90, base_y, 830, base_y], fill="#334155", width=2)
    x = 120
    for label, val, sat, col in bars:
        h = int(val / 1500 * 300)
        d3.rectangle([x, base_y - h, x + 76, base_y], fill=col)
        d3.text((x + 6, base_y - h - 46), f"{val}件", fill="#0f172a", font=f_sub)
        d3.text((x + 2, base_y - h - 22), f"满意{sat}", fill="#475569", font=f_small)
        d3.text((x + 2, base_y + 12), label, fill="#1e293b", font=f_body)
        x += 118
    d3.text((95, 502), "注：合计受理 5500 件；其中物业管理类满意率最低（80.4%），需重点督办。", fill="#475569", font=f_small)
    p3 = IMG_DIR / "hotline_chart_snapshot.png"
    img3.save(p3)

    samples = [
        {
            "id": "sample_food_permit",
            "filename": "food_permit_application.png",
            "title": "《食品经营许可证》申请表扫描件",
            "desc": "含经营者信息与3处待核查项（联系电话未填、健康证2025-11-30过期、未签章）",
            "suggested_prompt": "请识别这张《食品经营许可证》新办申请表中的全部关键字段，并以2026年12月10日为受理日期逐项审核材料是否存在缺漏或过期问题，同时检索相关法规说明申请材料不齐全时行政机关应在几日内一次性告知补正。",
        },
        {
            "id": "sample_biz_license",
            "filename": "business_license_sample.png",
            "title": "企业《营业执照》副本核验件",
            "desc": "广东嘉应智慧政务科技有限公司营业执照（含营业期限届满核验点）",
            "suggested_prompt": "请提取这张营业执照中的所有登记字段（名称、信用代码、法定代表人、注册资本、营业期限、住所），并按当前日期（2026年12月）核查该企业主体资格状态是否正常。",
        },
        {
            "id": "sample_hotline_chart",
            "filename": "hotline_chart_snapshot.png",
            "title": "12345热线季度诉求统计图截图",
            "desc": "六大诉求类别受理量与满意率柱状图（测试多模态看图+计算核验）",
            "suggested_prompt": "请读取这张统计图里六个类别的受理量与满意率，用计算器核算总受理量以及前三大类别占总量的百分比，并指出最需要督办整改的领域。",
        },
    ]
    (IMG_DIR / "manifest.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8")
    return samples


if __name__ == "__main__":
    ds = build_datasets()
    imgs = build_sample_images()
    print(f"已生成 {len(ds)} 套政务数据集 -> {DS_DIR}")
    print(f"已生成 {len(imgs)} 张多模态材料样例图 -> {IMG_DIR}")
