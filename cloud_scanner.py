#!/usr/bin/env python3
"""
Monitor de Ofertas y Precios — Escáner Nube 100% Gratis (Zero Dependencies, Python 3.10+)

Corre en GitHub Actions (ubuntu-latest) sin necesitar PC prendida ni pip install.
Soporta: VTEX, VTEX Search, WooCommerce, Tiendanube, Bidcom/Gadnic, Magento 2 GraphQL y Shopify.
Incluye:
- Extracción de EAN + catálogo sin descuento (OrderByTopSaleDESC) para detectar ofertas ocultas
- Comparador exhaustivo de Precio Real vs Mercado entre cadenas independientes
- Seguimiento de vigencia (offer_detected_at, is_active, vencidas 24h)
- Historial persistente de picos históricos (data/price_history_store.json)
- Alertas opcionales a Telegram y verificación anti-fugas antes de publicar web/
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import html as html_lib
import json
import math
import os
import re
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent
STORES_PATH = ROOT / "tiendas.json"
WEB_DATA_DIR = ROOT / "web" / "data"
SNAP_JSON_PATH = WEB_DATA_DIR / "snapshot.json"
SNAP_INLINE_PATH = WEB_DATA_DIR / "snapshot_inline.js"
LOCAL_DATA_DIR = ROOT / "data"
HIST_STORE_PATH = LOCAL_DATA_DIR / "price_history_store.json"
HIST_STORE_GZ_PATH = LOCAL_DATA_DIR / "price_history_store.json.gz"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
JSON_HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-AR,es;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}
HTML_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}

CHAIN_MAP = {
    "jumbo": "cencosud", "disco": "cencosud", "vea": "cencosud",
    "gadnic": "bidcom_grp", "bidcom": "bidcom_grp",
    "fravega": "fravega", "fravega_coser": "fravega",
    "cetrogar": "cetrogar", "cetrogar_coser": "cetrogar",
    "naldo": "naldo", "naldo_coser": "naldo",
    "pardo": "pardo", "pardo_coser": "pardo",
    "oncity": "oncity", "oncity_coser": "oncity",
    "coppel": "coppel", "coppel_coser": "coppel",
    "casasilvia": "casasilvia", "casasilvia_coser": "casasilvia",
    "carrefour": "carrefour", "carrefour_coser": "carrefour",
    "changomas": "gdn_arg", "changomas_coser": "gdn_arg", "masonline": "gdn_arg",
    "farmacity": "farmacity_grp", "simplicity": "farmacity_grp", "getthelook": "farmacity_grp",
}

PRIORITY_RUBROS = {"Impresión 3D & Filamentos", "Máquinas de Coser"}
PRIORITY_STORES = {"mujeresmagicas", "rojasglutenfree", "qpoint", "electrozone_afinidad", "crocs"}

KNOWN_ELECTRO_BRANDS = [
    "Noblex", "Philco", "Atma", "Siam", "Hisense", "Sanyo", "San Up", "Motorola",
    "Samsung", "LG", "Sony", "Philips", "Braun", "Oster", "Whirlpool", "Electrolux",
    "Liliana", "Moulinex", "JBL", "Xiaomi", "Lenovo", "HP", "Dell", "Asus", "Acer",
    "Apple", "Epson", "TCL", "BGH", "Gafa", "Drean", "Midea", "Surrey", "Peabody",
    "Ultracomb", "Winco", "Yelmo", "Gama", "Revlon", "Remington", "Babyliss",
    "Oral-B", "Nespresso", "Dolce Gusto", "Karcher", "Black+Decker", "Stanley",
    "DeWalt", "Makita", "Bosch",
]

BIDCOM_FAST_PATHS = ["/ofertas", "/ofertas-bomba", "/ofertas-dia", "/oportunidades", "/maquinas-de-coser", "/outlet"]
BIDCOM_FULL_PATHS = BIDCOM_FAST_PATHS + [
    "/ofertas-semanales", "/articulos-hogar", "/audio", "/bazar-y-cocina",
    "/belleza-y-cosmetica", "/celulares-y-relojes", "/climatizacion", "/computacion",
    "/deportes-y-fitness", "/gaming", "/herramientas-de-construccion", "/iluminacion",
    "/pequenos-cocina", "/salud", "/tv-y-video",
]

STOP_WORDS = {
    "de", "la", "el", "los", "las", "del", "con", "para", "por", "sin", "en", "al",
    "un", "una", "unos", "unas", "y", "o", "u", "x", "a", "e", "su", "sus", "the",
    "and", "for", "with", "by", "of", "in", "on", "to", "oferta", "envio", "gratis",
    "cuotas", "interes", "nuevo", "nueva", "original", "importado", "importada",
    "oficial", "garantia", "argentina", "promo", "promocion", "especial", "exclusivo",
    "exclusiva", "edicion", "unidad", "unidades", "unid", "color", "colores", "talle",
    "talles", "modelo", "linea", "serie", "marca", "perfume", "fragancia", "eau",
    "spray", "vaporizador", "vapo", "natural",
}
VARIANT_WORDS = {
    "mini", "pro", "max", "plus", "ultra", "lite", "mega", "combo", "ht", "xl",
    "xxl", "air", "neo", "fe", "se", "intense", "elixir", "extreme", "absolu",
    "sport", "noir", "le", "l", "ams", "cfs", "ifs", "multicolor",
}

RX_OUTLET = re.compile(r"outlet|usad[oa]|reacondicionad|refurb|caja abierta|exhibici[oó]n", re.I)
RX_PACK = re.compile(r"\b(x\s*[2-9]|x\s*1[0-9]|pack|combo|kit|set|cofre|estuche|duo|d[uú]o|tr[ií]o|caja\s*x|2x1|3x2)\b", re.I)
RX_TESTER = re.compile(r"\b(tester|probador|recarga|refill|repuesto|decant|vial|muestra|mini\s*talla)\b", re.I)
RX_VOL = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|cc|l|lt|lts|litro|litros)\b")
RX_WT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilo|kilos|g|gr|grs|gramos)\b")
RX_SCREEN = re.compile(r"(\d{2,3})\s*(?:pulgadas|pulg|\"|'')")
RX_STOR = re.compile(r"(\d+)\s*(gb|tb)\b")
RX_POW = re.compile(r"(\d+)\s*(w|watts|btu|frigorias|fg|mah)\b")
RX_NON_AL = re.compile(r"[^a-z0-9]+")

SSL_CTX = ssl.create_default_context()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_env_config() -> Dict[str, str]:
    cfg: Dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"^\s*([^#=]+?)\s*=\s*(.*)\s*$", line)
            if m:
                cfg[m.group(1).strip()] = m.group(2).strip().strip('"').strip("'")
    for k, v in os.environ.items():
        if v:
            cfg[k] = v
    return cfg


def parse_ars_number(raw: Any) -> float:
    s = re.sub(r"[^0-9.,]", "", str(raw or "")).strip()
    if not s:
        return 0.0
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", ".") if len(parts[-1]) == 2 else s.replace(",", "")
    elif "." in s:
        parts = s.split(".")
        if len(parts[-1]) == 3:
            s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def clean_text(raw: Any) -> str:
    txt = html_lib.unescape(re.sub(r"<[^>]+>", " ", str(raw or "")))
    return re.sub(r"\s+", " ", txt).strip()


def fold_text(s: str) -> str:
    if not s:
        return ""
    nfkd = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def valid_ean(raw: Any) -> str:
    digits = re.sub(r"\D", "", str(raw or "")).strip()
    if 8 <= len(digits) <= 14 and not re.match(r"^(\d)\1+$", digits) and not digits.startswith("000000"):
        return digits
    return ""


def http_request(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    method: str = "GET",
    body: Optional[bytes] = None,
    timeout: int = 14,
) -> Tuple[int, str, Optional[str]]:
    req = urllib.request.Request(url, data=body, headers=headers or JSON_HEADERS, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                try:
                    raw = gzip.decompress(raw)
                except Exception:
                    pass
            return resp.status, raw.decode("utf-8", errors="replace"), None
    except urllib.error.HTTPError as exc:
        return exc.code, "", f"HTTP {exc.code}"
    except Exception as exc:
        return 0, "", str(exc).replace("\n", " ")[:180]


def fetch_json(url: str, timeout: int = 14) -> Tuple[bool, str, Optional[str], Any]:
    code, body, err = http_request(url, headers=JSON_HEADERS, timeout=timeout)
    if code == 429:
        return False, "rate_limited", "HTTP 429 (pausado por cortesía)", None
    if code in (401, 403):
        return False, "blocked", f"HTTP {code} acceso restringido", None
    if code == 404:
        return False, "error", "API pública no disponible (404)", None
    if code < 200 or code >= 300:
        return False, "error", err or f"HTTP {code}", None
    if not body or body.lstrip().startswith("<"):
        return False, "blocked", f"Respuesta HTML/WAF (HTTP {code})", None
    try:
        return True, "ok", None, json.loads(body)
    except Exception as exc:
        return False, "error", f"JSON inválido: {exc}", None


def parse_vtex_product(raw: Dict[str, Any], store: Dict[str, Any], base: str) -> Optional[Dict[str, Any]]:
    pid = raw.get("productId")
    name = clean_text(raw.get("productName"))
    if not pid or not name or name.lower() == "test" or len(name) < 3:
        return None
    items = raw.get("items") or []
    if not items:
        return None

    best_price: Optional[float] = None
    best_list = 0.0
    best_seller = store["name"]
    best_img = ""
    best_ean = ""
    in_stock = False
    sizes: List[str] = []
    promos: List[str] = []
    size_keys = ("Talle", "Talles", "Tamaño", "Tamano", "Size", "Numero", "Número", "Talla")

    for sku in items:
        sku_img = ""
        imgs = sku.get("images") or []
        if imgs and imgs[0].get("imageUrl"):
            sku_img = str(imgs[0]["imageUrl"])
            if not best_img:
                best_img = sku_img
        sku_ean = valid_ean(sku.get("ean"))
        if sku_ean and not best_ean:
            best_ean = sku_ean

        sku_avail = False
        for seller in sku.get("sellers") or []:
            offer = seller.get("commertialOffer") or {}
            try:
                price = float(offer.get("Price") or 0.0)
                list_p = float(offer.get("ListPrice") or 0.0)
                qty = int(offer.get("AvailableQuantity") or 0)
            except (TypeError, ValueError):
                continue
            if qty > 0 and price >= 100.0:
                in_stock = True
                sku_avail = True
                if best_price is None or price < best_price:
                    best_price = price
                    best_list = max(list_p, price)
                    if seller.get("sellerName"):
                        best_seller = str(seller["sellerName"])
                    if sku_img:
                        best_img = sku_img
                    if sku_ean:
                        best_ean = sku_ean
                max_csi = 0
                for inst in offer.get("Installments") or []:
                    try:
                        if float(inst.get("InterestRate", 1)) == 0.0:
                            n_inst = int(inst.get("NumberOfInstallments") or 0)
                            if n_inst > max_csi:
                                max_csi = n_inst
                    except (TypeError, ValueError):
                        pass
                if max_csi >= 3:
                    lbl = f"{max_csi} cuotas sin interés"
                    if lbl not in promos:
                        promos.append(lbl)
        if sku_avail:
            for k in size_keys:
                vals = sku.get(k)
                if isinstance(vals, list):
                    for v in vals:
                        sv = str(v).strip()
                        if sv and len(sv) <= 12 and sv not in sizes:
                            sizes.append(sv)

    if best_price is None or best_price < 100.0:
        return None

    link = str(raw.get("link") or "")
    link_text = str(raw.get("linkText") or "")
    if link.startswith("http"):
        url = link
    elif link:
        url = f"{base}/{link.lstrip('/')}"
    elif link_text:
        url = f"{base}/{link_text}/p"
    else:
        return None

    return {
        "id": f"{store['id']}:{pid}",
        "store_id": store["id"],
        "store_name": store["name"],
        "rubro": store["rubro"],
        "platform": store["platform"],
        "name": name,
        "brand": clean_text(raw.get("brand")),
        "ean": best_ean,
        "seller": best_seller,
        "url": url,
        "image_url": best_img,
        "current_price": round(best_price, 2),
        "list_price": round(max(best_list, best_price), 2),
        "in_stock": in_stock,
        "sizes": sizes[:10],
        "promo_text": " · ".join(promos[:2]),
    }


def scrape_store(
    store: Dict[str, Any],
    pages_per_store: int,
    max_categories: int,
    timeout_sec: int,
    fast_mode: bool,
    env_cfg: Dict[str, str],
) -> Dict[str, Any]:
    t0 = time.monotonic()
    base = f"https://{store['domain'].rstrip('/')}"
    plat = str(store.get("platform") or "vtex").lower()
    found: Dict[str, Dict[str, Any]] = {}
    final_state = "ok"
    final_err: Optional[str] = None

    if plat == "3dinsumos":
        from insumos3d import category_urls, parse_products
        for url in category_urls(store):
            if time.monotonic() - t0 > 24:
                final_state, final_err = "warning", "Escaneo parcial por tiempo"
                break
            code, body, err = http_request(url, headers=HTML_HEADERS, timeout=timeout_sec)
            if code != 200:
                final_state, final_err = "warning", err or f"HTTP {code}"
                if code in (403, 429):
                    break
                continue
            found.update((p["id"], p) for p in parse_products(store, body))
            time.sleep(0.2)
    elif plat == "woocommerce":
        endpoint_groups = [
            [
                f"{base}/wp-json/wc/store/v1/products?on_sale=true&per_page=100&page=1",
                f"{base}/wp-json/wc/store/v1/products?on_sale=true&per_page=100&page=2",
            ],
            [
                f"{base}/wp-json/wc/store/v1/products?per_page=50&page=1",
                f"{base}/wp-json/wc/store/v1/products?per_page=50&page=2",
            ],
        ]
        any_ok = False
        stop_wc = False
        for grp in endpoint_groups:
            if stop_wc:
                break
            for idx_u, u in enumerate(grp):
                if time.monotonic() - t0 > 26:
                    stop_wc = True
                    break
                ok, st, err, data = fetch_json(u, timeout=timeout_sec)
                if not ok:
                    if st in ("rate_limited", "blocked"):
                        final_state, final_err = st, err
                        stop_wc = True
                    break
                any_ok = True
                arr = data if isinstance(data, list) else []
                for raw in arr:
                    pid = raw.get("id")
                    name = clean_text(raw.get("name"))
                    if not pid or not name or name.lower() == "test":
                        continue
                    prices = raw.get("prices") or {}
                    minor = int(prices.get("currency_minor_unit") or 0)
                    div = 10 ** minor if minor > 0 else 1.0
                    try:
                        price = float(prices.get("price") or 0) / div
                        reg = float(prices.get("regular_price") or price * div) / div
                    except (TypeError, ValueError):
                        continue
                    if price < 100.0:
                        continue
                    imgs = raw.get("images") or []
                    img = str(imgs[0].get("src") or "") if imgs else ""
                    in_stk = bool(raw.get("is_in_stock", True))
                    key = f"{store['id']}:{pid}"
                    found[key] = {
                        "id": key, "store_id": store["id"], "store_name": store["name"],
                        "rubro": store["rubro"], "platform": "woocommerce", "name": name,
                        "brand": store["name"], "ean": "", "seller": store["name"],
                        "url": str(raw.get("permalink") or base), "image_url": img,
                        "current_price": round(price, 2), "list_price": round(max(reg, price), 2),
                        "in_stock": in_stk, "sizes": [],
                        "promo_text": "Oferta Tienda" if reg > price else "",
                    }
                if idx_u == 0 and len(arr) < 50:
                    break
                time.sleep(0.2)
        if not any_ok and final_state == "ok":
            final_state, final_err = "error", "WooCommerce Store API no respondió"

    elif plat == "tiendanube":
        tn_pages = (1, 2) if fast_mode else (1, 2, 3, 4)
        for page in tn_pages:
            if page > 1 and time.monotonic() - t0 > 24:
                break
            code, html_body, err = http_request(f"{base}/productos/?page={page}", headers=HTML_HEADERS, timeout=timeout_sec)
            if code < 200 or code >= 300:
                if page == 1:
                    final_state = "blocked" if code in (401, 403) else ("rate_limited" if code == 429 else "error")
                    final_err = err or f"HTTP {code}"
                break
            before_cnt = len(found)
            chunks = re.split(r'(?=data-product-id=")', html_body)
            for chunk in chunks[1:]:
                m_id = re.match(r'data-product-id="(\d+)"', chunk[:64])
                if not m_id:
                    continue
                raw_pid = m_id.group(1)
                price, reg, in_stk, img = 0.0, 0.0, True, ""
                v_start = chunk.find('data-variants="')
                clean_blk = chunk
                if 0 <= v_start < 4000:
                    v_val_start = v_start + 15
                    v_end = chunk.find('"', v_val_start)
                    if v_end > v_val_start:
                        v_raw = chunk[v_val_start:v_end]
                        for pm in re.finditer(r"price_number&quot;:(\d+(?:\.\d+)?)", v_raw):
                            vp = float(pm.group(1))
                            if vp >= 100.0 and (price == 0.0 or vp < price):
                                price = vp
                        for cm in re.finditer(r"compare_at_price_number&quot;:(\d+(?:\.\d+)?)", v_raw):
                            vc = float(cm.group(1))
                            if vc > reg:
                                reg = vc
                        if price > 0 and reg < price:
                            reg = price
                        m_vi = re.search(r"image_url&quot;:&quot;([^&]+)&quot;", v_raw)
                        if m_vi:
                            img = m_vi.group(1).replace("\\/", "/")
                        if "available&quot;:true" in v_raw:
                            in_stk = True
                        elif "available&quot;:false" in v_raw:
                            in_stk = False
                        clean_blk = chunk[:v_start] + chunk[v_end + 1 :]
                blk = clean_blk[:14000]
                m_url = re.search(r'href="(https?://[^"]+/productos/[^"]+)"', blk) or re.search(r'href="(/productos/[^"]+)"', blk)
                if not m_url:
                    continue
                u = m_url.group(1)
                if u.startswith("/"):
                    u = f"{base}{u}"
                m_title = (
                    re.search(r"js-item-name[^>]*>\s*([^<]{3,180})<", blk)
                    or re.search(r'href="[^"]+/productos/[^"]+"[^>]*title="([^"]{3,180})"', blk)
                    or re.search(r'title="([^"]{4,160})"', blk)
                )
                if not m_title:
                    continue
                name = clean_text(m_title.group(1))
                if price < 100.0:
                    mp = re.search(r"js-price-display[^>]*>([\s\S]{1,40}?)<", blk)
                    mc = re.search(r"js-compare-price-display[^>]*>([\s\S]{1,40}?)<", blk)
                    if mp:
                        price = parse_ars_number(mp.group(1))
                    reg = parse_ars_number(mc.group(1)) if mc else price
                if price < 100.0:
                    continue
                if not img:
                    mi = re.search(r'data-srcset="(//[^" ]+|https?://[^" ]+)"', blk) or re.search(r'data-src="(//[^"]+|https?://[^"]+)"', blk)
                    if mi:
                        img = mi.group(1)
                if img.startswith("//"):
                    img = f"https:{img}"
                key = f"{store['id']}:{raw_pid}"
                found[key] = {
                    "id": key, "store_id": store["id"], "store_name": store["name"],
                    "rubro": store["rubro"], "platform": "tiendanube", "name": name,
                    "brand": store["name"], "ean": "", "seller": store["name"],
                    "url": u, "image_url": img,
                    "current_price": round(price, 2), "list_price": round(max(reg, price), 2),
                    "in_stock": in_stk, "sizes": [],
                    "promo_text": f"Oferta {store['rubro']}" if reg > price else "",
                }
            # Fallback JSON-LD (e.g. impresoras3d.com.ar)
            if len(found) == before_cnt:
                for part in html_body.split("application/ld+json")[1:]:
                    gt = part.find(">")
                    end = part.find("</script>")
                    if gt < 0 or end <= gt:
                        continue
                    try:
                        obj = json.loads(part[gt + 1 : end].strip())
                        if obj.get("@type") != "Product" or not obj.get("name"):
                            continue
                        offers = obj.get("offers")
                        offer = offers[0] if isinstance(offers, list) and offers else offers
                        if not isinstance(offer, dict):
                            continue
                        price = parse_ars_number(offer.get("price"))
                        if price < 100.0:
                            continue
                        u = (obj.get("mainEntityOfPage") or {}).get("@id") or offer.get("url") or base
                        raw_img = obj.get("image")
                        img = raw_img[0] if isinstance(raw_img, list) and raw_img else str(raw_img or "")
                        in_stk = "OutOfStock" not in str(offer.get("availability") or "")
                        slug = re.sub(r"[^a-zA-Z0-9_-]", "", re.sub(r"https?://[^/]+", "", str(u))) or str(abs(hash(obj["name"])))
                        key = f"{store['id']}:{slug}"
                        found[key] = {
                            "id": key, "store_id": store["id"], "store_name": store["name"],
                            "rubro": store["rubro"], "platform": "tiendanube",
                            "name": clean_text(obj["name"]), "brand": store["name"], "ean": "",
                            "seller": store["name"], "url": str(u), "image_url": str(img),
                            "current_price": round(price, 2), "list_price": round(price, 2),
                            "in_stock": in_stk, "sizes": [], "promo_text": "",
                        }
                    except Exception:
                        pass
            if len(found) == before_cnt and page > 1:
                break
            time.sleep(0.25)

    elif plat == "bidcom":
        paths = BIDCOM_FAST_PATHS if fast_mode else BIDCOM_FULL_PATHS
        any_ok = False
        for path in paths:
            if time.monotonic() - t0 > 38:
                break
            req_to = timeout_sec + 10 if path == "/outlet" else timeout_sec + 6
            code, html_body, _ = http_request(f"{base}{path}", headers=HTML_HEADERS, timeout=req_to)
            if code != 200 or not html_body:
                continue
            any_ok = True
            is_outlet_path = path in ("/outlet", "/oportunidades")
            is_coser_path = path == "/maquinas-de-coser"
            for chunk in re.split(r"(?=data-list-item\b)", html_body)[1:]:
                parsed_ok = False
                dp_pos = chunk.find("data-product='")
                if 0 <= dp_pos < 2500:
                    dp_start = dp_pos + 14
                    dp_end = chunk.find("'", dp_start)
                    if dp_end > dp_start:
                        try:
                            p_json = json.loads(html_lib.unescape(chunk[dp_start:dp_end]))
                            if str(p_json.get("en_pausa") or "0") == "1" or str(p_json.get("consultar_precio") or "0") == "1":
                                continue
                            name = clean_text(p_json.get("post_title") or p_json.get("title") or "")
                            price = parse_ars_number(p_json.get("precio"))
                            if name and price >= 100.0:
                                reg = parse_ars_number(p_json.get("precio_tachado"))
                                if reg < price:
                                    disc_v = float(p_json.get("descuento") or 0)
                                    reg = round(price / (1.0 - disc_v / 100.0), 2) if 0 < disc_v < 95 else price
                                cat_slug = str(p_json.get("categoria_principal_slug") or p_json.get("categoria_principal") or "").strip("/")
                                post_slug = str(p_json.get("post_name") or p_json.get("name") or "").strip("/")
                                if cat_slug and post_slug:
                                    u = f"{base}/{cat_slug}/{post_slug}"
                                elif post_slug:
                                    u = f"{base}/{post_slug}"
                                else:
                                    after_dp = chunk[dp_end : dp_end + 600]
                                    mh = re.search(r"href\s*=\s*['\"]([^'\"#\s]+)['\"]", after_dp)
                                    u = mh.group(1) if mh else base
                                    if not u.startswith("http"):
                                        u = f"{base}/{u.lstrip('/')}"
                                img = str(p_json.get("foto") or "").strip()
                                if not img and isinstance(p_json.get("milxmil"), list) and p_json["milxmil"]:
                                    img = str(p_json["milxmil"][0])
                                raw_id = str(p_json.get("codigo_aguila") or p_json.get("CodigoAguila") or p_json.get("ID") or abs(hash(u)))
                                key = f"{store['id']}:{raw_id}"
                                tags: List[str] = []
                                if is_outlet_path or RX_OUTLET.search(f"{name} {u}"):
                                    tags.append("OUTLET / USADO")
                                tipo_of = str(p_json.get("tipo_oferta") or "").lower()
                                if "bomba" in tipo_of or "picante" in tipo_of or "OFERTA BOMBA" in chunk[dp_end : dp_end + 1500].upper():
                                    tags.append("Oferta Bomba")
                                if str(p_json.get("envio_gratis") or "0") == "1":
                                    tags.append("Envío Gratis")
                                if key in found and "OUTLET" in found[key].get("promo_text", "") and "OUTLET / USADO" not in tags:
                                    tags.insert(0, "OUTLET / USADO")
                                rubro = "Máquinas de Coser" if (is_coser_path or re.search(r"m[aá]quina de coser|overlock", name, re.I)) else store["rubro"]
                                brand = clean_text(p_json.get("marca") or "") or store["name"]
                                ean = valid_ean(p_json.get("ean"))
                                found[key] = {
                                    "id": key, "store_id": store["id"], "store_name": store["name"],
                                    "rubro": rubro, "platform": "bidcom", "name": name,
                                    "brand": brand, "ean": ean, "seller": store["name"],
                                    "url": u, "image_url": img,
                                    "current_price": round(price, 2), "list_price": round(max(reg, price), 2),
                                    "in_stock": True, "sizes": [], "promo_text": " · ".join(tags),
                                }
                                parsed_ok = True
                        except Exception:
                            parsed_ok = False
                if parsed_ok:
                    continue
                # Fallback HTML regex if data-product JSON is absent
                blk = chunk[:8000]
                mt = re.search(r"<h[23][^>]*>([\s\S]{3,200}?)</h[23]>", blk)
                if not mt:
                    continue
                name = clean_text(mt.group(1))
                mu = re.search(r'href\s*=\s*"([^"#\s]+)"', blk) or re.search(r"href\s*=\s*'([^'#\s]+)'", blk)
                if not mu:
                    continue
                u = mu.group(1).strip()
                if not u.startswith("http"):
                    u = f"{base}/{u.lstrip('/')}"
                mn = re.search(r'class="price-desc"[\s\S]{0,250}?\$([\d.,]+)', blk)
                if not mn:
                    continue
                price = parse_ars_number(mn.group(1))
                if price < 100.0:
                    continue
                mo = re.search(r'class="precio-anterior[^"]*"[^>]*>\s*\$([\d.,]+)', blk)
                reg = parse_ars_number(mo.group(1)) if mo else price
                mi = re.search(r'<img[^>]*src="(https?://images\.bidcom\.com\.ar[^"]+)"', blk) or re.search(r'<img[^>]*src="(https?://[^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"', blk)
                img = mi.group(1) if mi else ""
                mc = re.search(r"COD\.\s*([A-Za-z0-9_-]+)", blk)
                raw_id = mc.group(1) if mc else str(abs(hash(u)))
                key = f"{store['id']}:{raw_id}"
                tags = []
                if is_outlet_path or RX_OUTLET.search(f"{name} {u}"):
                    tags.append("OUTLET / USADO")
                if re.search(r"OFERTA BOMBA", blk, re.I):
                    tags.append("Oferta Bomba")
                if re.search(r"Llega\s*<b>Gratis</b>", blk, re.I):
                    tags.append("Envío Gratis")
                if key in found and "OUTLET" in found[key].get("promo_text", "") and "OUTLET / USADO" not in tags:
                    tags.insert(0, "OUTLET / USADO")
                rubro = "Máquinas de Coser" if (is_coser_path or re.search(r"m[aá]quina de coser|overlock", name, re.I)) else store["rubro"]
                found[key] = {
                    "id": key, "store_id": store["id"], "store_name": store["name"],
                    "rubro": rubro, "platform": "bidcom", "name": name,
                    "brand": store["name"], "ean": "", "seller": store["name"],
                    "url": u, "image_url": img,
                    "current_price": round(price, 2), "list_price": round(max(reg, price), 2),
                    "in_stock": True, "sizes": [], "promo_text": " · ".join(tags),
                }
            time.sleep(0.15)
        if not any_ok:
            final_state, final_err = "error", "No se pudieron consultar categorías"

    elif plat == "magento":
        gql_headers = dict(JSON_HEADERS)
        gql_headers["Content-Type"] = "application/json"
        store_code = str(store.get("store_code") or "")
        if store_code:
            gql_headers["Store"] = store_code
        auth_prefix = str(store.get("auth_env_prefix") or "")
        if auth_prefix:
            u_email = env_cfg.get(f"{auth_prefix}_EMAIL", "")
            u_pass = env_cfg.get(f"{auth_prefix}_PASSWORD", "")
            if u_email and u_pass:
                m_body = json.dumps({
                    "query": "mutation($e:String!,$p:String!){generateCustomerToken(email:$e,password:$p){token}}",
                    "variables": {"e": u_email, "p": u_pass},
                }).encode("utf-8")
                ac, ab, _ = http_request(f"{base}/graphql", headers=gql_headers, method="POST", body=m_body, timeout=timeout_sec)
                if 200 <= ac < 300 and ab:
                    try:
                        tok = (json.loads(ab).get("data") or {}).get("generateCustomerToken", {}).get("token")
                        if tok:
                            gql_headers["Authorization"] = f"Bearer {tok}"
                    except Exception:
                        pass
        max_mg_pages = 4 if fast_mode else 8
        include_img = True
        any_ok = False
        mp = 1
        while mp <= max_mg_pages:
            if mp > 1 and time.monotonic() - t0 > 28:
                break
            img_field = "small_image { url } " if include_img else ""
            q_body = json.dumps({
                "query": f"{{ products(filter: {{}}, pageSize: 100, currentPage: {mp}) {{ total_count items {{ sku name url_key stock_status {img_field}price_range {{ minimum_price {{ regular_price {{ value }} final_price {{ value }} discount {{ percent_off }} }} }} }} }} }}"
            }).encode("utf-8")
            code, body, err = http_request(f"{base}/graphql", headers=gql_headers, method="POST", body=q_body, timeout=timeout_sec + 4)
            if include_img and mp == 1 and code in (400, 403):
                include_img = False
                continue
            if code < 200 or code >= 300:
                if not any_ok:
                    if code == 400:
                        final_state, final_err = "warning", "Sitio en mantenimiento o GraphQL restringido (HTTP 400)"
                    elif code in (401, 403):
                        final_state, final_err = "blocked", "HTTP 403 (protegido por Cloudflare / WAF anti-bot)"
                    elif code == 429:
                        final_state, final_err = "rate_limited", "HTTP 429 (pausado por cortesía)"
                    else:
                        final_state, final_err = "error", err or f"HTTP {code}"
                break
            if not body or body.lstrip().startswith("<"):
                final_state = "warning" if "mantenimiento" in body.lower() else "blocked"
                final_err = "Sitio en mantenimiento" if final_state == "warning" else "Respuesta HTML/WAF"
                break
            try:
                parsed = json.loads(body)
            except Exception:
                break
            any_ok = True
            prod_node = (parsed.get("data") or {}).get("products") or {}
            arr_items = prod_node.get("items") or []
            if not arr_items:
                break
            for raw in arr_items:
                sku = raw.get("sku")
                name = clean_text(raw.get("name"))
                if not sku or not name:
                    continue
                mp_node = (raw.get("price_range") or {}).get("minimum_price") or {}
                price = float((mp_node.get("final_price") or {}).get("value") or 0)
                reg = float((mp_node.get("regular_price") or {}).get("value") or price)
                if price < 100.0:
                    continue
                img = str((raw.get("small_image") or {}).get("url") or "")
                url_key = str(raw.get("url_key") or "")
                u = f"{base}/{url_key}.html" if url_key else base
                in_stk = str(raw.get("stock_status") or "") == "IN_STOCK"
                det_brand = next((kb for kb in KNOWN_ELECTRO_BRANDS if re.search(rf"\b{re.escape(kb)}\b", name, re.I)), "")
                key = f"{store['id']}:{sku}"
                found[key] = {
                    "id": key, "store_id": store["id"], "store_name": store["name"],
                    "rubro": store["rubro"], "platform": "magento", "name": name,
                    "brand": det_brand, "ean": "", "seller": store["name"],
                    "url": u, "image_url": img,
                    "current_price": round(price, 2), "list_price": round(max(reg, price), 2),
                    "in_stock": in_stk, "sizes": [],
                    "promo_text": f"Precio Afinidad ({store['name']})" if reg > price else ("Precio Afinidad" if store_code == "afinidad" else ""),
                }
            tot_cnt = int(prod_node.get("total_count") or 0)
            if mp * 100 >= tot_cnt or len(arr_items) < 100:
                break
            mp += 1
            time.sleep(0.15)

    elif plat == "shopify":
        sh_ok = False
        for sp in ((1,) if fast_mode else (1, 2)):
            ok, st, err, data = fetch_json(f"{base}/products.json?limit=250&page={sp}", timeout=timeout_sec)
            if not ok:
                if sp == 1 and st in ("rate_limited", "blocked"):
                    code, html_body, _ = http_request(f"{base}/", headers=HTML_HEADERS, timeout=timeout_sec)
                    if code == 200 and html_body:
                        for cm in re.finditer(r"<product-card\b[\s\S]{1,12000}?</product-card>", html_body):
                            blk = cm.group(0)
                            mh = re.search(r'data-product-handle="([^"]+)"', blk) or re.search(r'href="/products/([^"?#]+)"', blk)
                            mt = re.search(r'class="product-card-title"[^>]*>\s*([^<]{2,160})<', blk) or re.search(r'title="([^"]{2,160})"', blk)
                            if not mh or not mt:
                                continue
                            handle = mh.group(1).strip()
                            title = clean_text(mt.group(1))
                            mc = re.search(r'data-color-name="([^"]{2,40})"', blk)
                            if mc:
                                col = clean_text(mc.group(1))
                                if col and col.lower() not in title.lower():
                                    title = f"{title} ({col})"
                            mdp = re.search(r'data-product-price="([\d.,]+)"', blk)
                            price = parse_ars_number(mdp.group(1)) if mdp else 0.0
                            if price < 100.0:
                                continue
                            mdel = re.search(r"<del[^>]*>[\s\S]{0,80}?\$([\d.,]+)", blk)
                            reg = max(price, parse_ars_number(mdel.group(1))) if mdel else price
                            mi = re.search(r'product-primary-image[^>]*\bsrc="(//[^"]+|https?://[^"]+)"', blk)
                            img = mi.group(1) if mi else ""
                            if img.startswith("//"):
                                img = f"https:{img}"
                            key = f"{store['id']}:{handle}"
                            found[key] = {
                                "id": key, "store_id": store["id"], "store_name": store["name"],
                                "rubro": store["rubro"], "platform": "shopify", "name": title,
                                "brand": store["name"], "ean": "", "seller": store["name"],
                                "url": f"{base}/products/{handle}", "image_url": img,
                                "current_price": round(price, 2), "list_price": round(reg, 2),
                                "in_stock": True, "sizes": [],
                                "promo_text": f"Oferta {store['name']}" if reg > price else "Destacado web oficial",
                            }
                        if found:
                            sh_ok, final_state, final_err = True, "ok", None
                        else:
                            final_state, final_err = st, err
                    else:
                        final_state, final_err = st, err
                elif not sh_ok:
                    final_state, final_err = st, err
                break
            sh_ok = True
            raw_arr = (data or {}).get("products") or []
            if not raw_arr:
                break
            for raw in raw_arr:
                pid = raw.get("id")
                title = clean_text(raw.get("title"))
                if not pid or not title:
                    continue
                handle = str(raw.get("handle") or "")
                best_p: Optional[float] = None
                best_reg = 0.0
                in_stk = False
                sizes: List[str] = []
                for v in raw.get("variants") or []:
                    try:
                        vp = float(v.get("price") or 0)
                        vc = float(v.get("compare_at_price") or 0)
                    except (TypeError, ValueError):
                        continue
                    if bool(v.get("available", True)) and vp >= 100.0:
                        in_stk = True
                        if best_p is None or vp < best_p:
                            best_p = vp
                            best_reg = max(vc, vp)
                        opt = str(v.get("option1") or "").strip()
                        if opt and opt.lower() != "default title" and len(opt) <= 12 and opt not in sizes:
                            sizes.append(opt)
                if best_p is None or best_p < 100.0:
                    continue
                imgs = raw.get("images") or []
                img = str(imgs[0].get("src") or "") if imgs else ""
                key = f"{store['id']}:{pid}"
                found[key] = {
                    "id": key, "store_id": store["id"], "store_name": store["name"],
                    "rubro": store["rubro"], "platform": "shopify", "name": title,
                    "brand": clean_text(raw.get("vendor")) or store["name"], "ean": "",
                    "seller": store["name"], "url": f"{base}/products/{handle}" if handle else base,
                    "image_url": img, "current_price": round(best_p, 2),
                    "list_price": round(max(best_reg, best_p), 2),
                    "in_stock": in_stk, "sizes": sizes[:10],
                    "promo_text": f"Oferta {store['name']}" if best_reg > best_p else "",
                }
            if len(raw_arr) < 250:
                break
            time.sleep(0.25)

    elif plat == "vtex_search":
        q_term = urllib.parse.quote(str(store.get("query") or ""))
        for p in (0, 1):
            u = f"{base}/api/catalog_system/pub/products/search?ft={q_term}&O=OrderByBestDiscountDESC&_from={p*50}&_to={p*50+49}"
            ok, st, err, data = fetch_json(u, timeout=timeout_sec)
            if not ok:
                if p == 0:
                    final_state, final_err = st, err
                break
            arr = data if isinstance(data, list) else []
            if not arr:
                break
            for raw in arr:
                parsed = parse_vtex_product(raw, store, base)
                if parsed:
                    found[parsed["id"]] = parsed
            if len(arr) < 50:
                break
            time.sleep(0.2)

    else:
        # VTEX: Best discounts + Top selling (0% OFF real prices) + Categories
        for p in range(pages_per_store):
            if p > 0 and time.monotonic() - t0 > 20:
                break
            u = f"{base}/api/catalog_system/pub/products/search?O=OrderByBestDiscountDESC&_from={p*50}&_to={p*50+49}"
            ok, st, err, data = fetch_json(u, timeout=timeout_sec)
            if not ok:
                if st in ("rate_limited", "blocked") or p == 0:
                    final_state, final_err = st, err
                break
            arr = data if isinstance(data, list) else []
            if not arr:
                break
            for raw in arr:
                parsed = parse_vtex_product(raw, store, base)
                if parsed:
                    found[parsed["id"]] = parsed
            if len(arr) < 50:
                break
            time.sleep(0.2)

        if final_state == "ok" and time.monotonic() - t0 < 24:
            ok, st, err, data = fetch_json(f"{base}/api/catalog_system/pub/products/search?O=OrderByTopSaleDESC&_from=0&_to=49", timeout=timeout_sec)
            if ok and isinstance(data, list):
                for raw in data:
                    parsed = parse_vtex_product(raw, store, base)
                    if parsed:
                        found[parsed["id"]] = parsed
            elif st in ("rate_limited", "blocked"):
                final_state, final_err = st, err
            time.sleep(0.15)

        if final_state == "ok" and max_categories > 0 and time.monotonic() - t0 < 26:
            ok, _, _, tree = fetch_json(f"{base}/api/catalog_system/pub/category/tree/1", timeout=timeout_sec)
            if ok and isinstance(tree, list):
                for cat in tree[:max_categories]:
                    if time.monotonic() - t0 > 28:
                        break
                    cid = cat.get("id") if isinstance(cat, dict) else None
                    if not cid:
                        continue
                    ok2, st2, err2, data2 = fetch_json(
                        f"{base}/api/catalog_system/pub/products/search?fq=C:/{cid}/&O=OrderByBestDiscountDESC&_from=0&_to=39",
                        timeout=timeout_sec,
                    )
                    if not ok2:
                        if st2 in ("rate_limited", "blocked"):
                            final_state, final_err = st2, err2
                            break
                        continue
                    for raw in (data2 if isinstance(data2, list) else []):
                        parsed = parse_vtex_product(raw, store, base)
                        if parsed:
                            found[parsed["id"]] = parsed
                    time.sleep(0.15)

    dur = round(time.monotonic() - t0, 2)
    items = list(found.values())
    if not items and final_state == "ok":
        final_state, final_err = "warning", "Sin productos disponibles en la API pública"
    return {
        "store_id": store["id"], "name": store["name"], "domain": store["domain"],
        "rubro": store["rubro"], "platform": store["platform"],
        "status": final_state, "last_error": final_err,
        "duration_sec": dur, "items": items,
    }


def compress_price_history(raw_hist: List[Dict[str, Any]], now_iso: str, max_points: int = 25) -> List[Dict[str, Any]]:
    clean: List[Dict[str, Any]] = []
    # Sort chronologically first so merged history from multiple backups stays ordered
    parsed_pts: List[Tuple[str, float]] = []
    for pt in raw_hist or []:
        if not isinstance(pt, dict):
            continue
        try:
            pr = float(pt.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if pr < 100.0:
            continue
        dt = str(pt.get("date") or now_iso)
        parsed_pts.append((dt, round(pr, 2)))
    parsed_pts.sort(key=lambda x: x[0])

    for dt, pr in parsed_pts:
        if clean:
            last_pr = float(clean[-1]["price"])
            diff_abs = abs(pr - last_pr)
            diff_pct = (diff_abs / last_pr * 100.0) if last_pr > 0 else 100.0
            if diff_abs < 100.0 and diff_pct < 1.0:
                continue
        clean.append({"price": pr, "date": dt})

    if len(clean) <= max_points:
        return clean

    keep: Set[int] = {0, len(clean) - 1}
    min_i = max_i = 0
    min_v = max_v = clean[0]["price"]
    big_drop_i, big_drop_pct = -1, 0.0
    big_jump_i, big_jump_pct = -1, 0.0
    for k in range(1, len(clean)):
        v = clean[k]["price"]
        pv = clean[k - 1]["price"]
        if v < min_v:
            min_v, min_i = v, k
        if v > max_v:
            max_v, max_i = v, k
        if pv > 0:
            chg = (v - pv) / pv * 100.0
            if chg < 0 and abs(chg) > big_drop_pct:
                big_drop_pct, big_drop_i = abs(chg), k
            if chg > 0 and chg > big_jump_pct:
                big_jump_pct, big_jump_i = chg, k
    keep.update({min_i, max_i})
    if big_drop_i >= 0:
        keep.add(big_drop_i)
    if big_jump_i >= 0:
        keep.add(big_jump_i)

    # Preserve long-term milestone anchors (~10d, ~30d, ~90d, ~180d, ~365d ago)
    try:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        ts_list = []
        for idx, pt in enumerate(clean):
            try:
                ts_list.append((idx, datetime.fromisoformat(pt["date"].replace("Z", "+00:00"))))
            except Exception:
                pass
        for days_ago in (10, 30, 90, 180, 365):
            target_dt = now_dt - timedelta(days=days_ago)
            best_idx = None
            best_delta = timedelta(days=days_ago * 0.4 + 3)
            for idx, pt_dt in ts_list:
                d = abs(pt_dt - target_dt)
                if d < best_delta:
                    best_delta = d
                    best_idx = idx
            if best_idx is not None:
                keep.add(best_idx)
    except Exception:
        pass

    for k in range(len(clean) - 2, 0, -1):
        if len(keep) >= max_points:
            break
        keep.add(k)
    return [clean[i] for i in sorted(keep)]


def run_market_comparison(products: List[Dict[str, Any]]) -> Tuple[int, int, int]:
    t0 = time.monotonic()
    n = len(products)
    feats: List[Dict[str, Any]] = []
    ean_buckets: Dict[str, List[int]] = {}
    inv_index: Dict[str, List[int]] = {}

    for i, p in enumerate(products):
        sid = str(p.get("store_id") or "").lower()
        chain = CHAIN_MAP.get(sid, sid)
        rubro = str(p.get("rubro") or "")
        norm = fold_text(str(p.get("name") or ""))
        norm_full = f"{norm} {fold_text(str(p.get('promo_text') or ''))}"
        is_outlet = bool(RX_OUTLET.search(norm_full))
        is_pack = bool(RX_PACK.search(norm))
        is_tester = bool(RX_TESTER.search(norm))

        vol_key = ""
        mv = RX_VOL.search(norm)
        if mv:
            v_num = float(mv.group(1).replace(",", "."))
            if mv.group(2) in ("l", "lt", "lts", "litro", "litros"):
                v_num *= 1000.0
            if v_num > 0:
                vol_key = str(round(v_num))

        wt_key = ""
        mw = RX_WT.search(norm)
        if mw:
            w_num = float(mw.group(1).replace(",", "."))
            if mw.group(2) in ("kg", "kilo", "kilos"):
                w_num *= 1000.0
            if w_num > 0:
                wt_key = str(round(w_num))

        ms = RX_SCREEN.search(norm)
        scr_key = ms.group(1) if ms else ""

        mst = RX_STOR.search(norm)
        stor_key = ""
        if mst:
            sn = int(mst.group(1))
            if mst.group(2) == "tb":
                sn *= 1024
            stor_key = str(sn)

        mpw = RX_POW.search(norm)
        pow_key = f"{mpw.group(1)}{mpw.group(2)}" if mpw else ""

        perf_conc = ""
        if rubro == "Perfumería & Farmacia":
            if re.search(r"\b(eau de parfum|edp)\b", norm):
                perf_conc = "edp"
            elif re.search(r"\b(eau de toilette|edt)\b", norm):
                perf_conc = "edt"
            elif re.search(r"\belixir\b", norm):
                perf_conc = "elixir"
            elif re.search(r"\b(extrait|le parfum|parfum)\b", norm):
                perf_conc = "parfum"
            elif re.search(r"\b(cologne|edc)\b", norm):
                perf_conc = "edc"
            elif re.search(r"\b(body splash|body mist|splash)\b", norm):
                perf_conc = "splash"

        gender = ""
        if re.search(r"\b(hombre|homme|masculino|men|for him|pour homme)\b", norm):
            gender = "m"
        elif re.search(r"\b(mujer|femme|femenino|women|for her|pour femme|dama)\b", norm):
            gender = "f"

        tok_text = re.sub(r"\beau de parfum\b", " edp ", norm)
        tok_text = re.sub(r"\beau de toilette\b", " edt ", tok_text)
        tok_text = re.sub(r"(\d+)\s*(ml|cc|gr|grs|g|kg|gb|tb|w|mah)\b", r"\1\2", tok_text)

        brand_norm = fold_text(str(p.get("brand") or ""))
        store_norm = fold_text(str(p.get("store_name") or ""))
        if not brand_norm or brand_norm == store_norm or brand_norm in ("generico", "generica", "sin marca", "varios", "otros", "tienda"):
            brand_norm = ""

        tokens: Set[str] = set()
        models: Set[str] = set()
        variants: Set[str] = set()
        for tk in RX_NON_AL.split(tok_text):
            if len(tk) < 2 or tk in STOP_WORDS:
                continue
            tokens.add(tk)
            if tk in VARIANT_WORDS:
                variants.add(tk)
            if any(ch.isdigit() for ch in tk) and not re.match(r"^(202[0-9]|199\d|3d|\d+(?:ml|cc|g|gr|kg|gb|tb|w|v|cm|mm|hz|mp))$", tk):
                models.add(tk)
        if brand_norm:
            for btk in RX_NON_AL.split(brand_norm):
                if len(btk) >= 2 and btk not in STOP_WORDS:
                    tokens.add(btk)

        ean = valid_ean(p.get("ean"))
        feats.append({
            "chain": chain, "rubro": rubro, "price": float(p.get("current_price") or 0),
            "in_stock": bool(p.get("in_stock")), "ean": ean, "brand": brand_norm,
            "is_outlet": is_outlet, "is_pack": is_pack, "is_tester": is_tester,
            "vol": vol_key, "wt": wt_key, "scr": scr_key, "stor": stor_key,
            "pow": pow_key, "conc": perf_conc, "gender": gender,
            "tokens": tokens, "models": models, "variants": variants,
        })
        if ean:
            ean_buckets.setdefault(ean, []).append(i)
        for tk in tokens:
            inv_index.setdefault(f"{rubro}|{tk}", []).append(i)

    matched_total = market_deals = hidden_deals = 0

    for i, fa in enumerate(feats):
        if fa["price"] < 100.0:
            continue
        peer_best: Dict[str, Tuple[int, float, str, float]] = {}

        if fa["ean"] and len(ean_buckets.get(fa["ean"], [])) > 1:
            for j in ean_buckets[fa["ean"]]:
                if j == i:
                    continue
                fb = feats[j]
                if fb["chain"] == fa["chain"] or fb["price"] < 100.0 or not fb["in_stock"]:
                    continue
                if fa["is_outlet"] != fb["is_outlet"] or fa["is_pack"] != fb["is_pack"] or fa["is_tester"] != fb["is_tester"]:
                    continue
                ratio = max(fa["price"], fb["price"]) / min(fa["price"], fb["price"])
                if ratio > 5.0:
                    continue
                prev = peer_best.get(fb["chain"])
                if prev is None or fb["price"] < prev[3]:
                    peer_best[fb["chain"]] = (j, 1.0, "ean", fb["price"])

        if len(fa["tokens"]) >= 2:
            cand_counts: Dict[int, int] = {}
            for tk in fa["tokens"]:
                lst = inv_index.get(f"{fa['rubro']}|{tk}")
                if not lst or len(lst) < 2 or len(lst) > 140:
                    continue
                for j in lst:
                    if j != i:
                        cand_counts[j] = cand_counts.get(j, 0) + 1

            for j, common in cand_counts.items():
                if common < 2:
                    continue
                fb = feats[j]
                if fb["chain"] == fa["chain"] or fb["price"] < 100.0 or not fb["in_stock"]:
                    continue
                if fb["chain"] in peer_best and peer_best[fb["chain"]][2] == "ean":
                    continue
                if fa["is_outlet"] != fb["is_outlet"] or fa["is_pack"] != fb["is_pack"] or fa["is_tester"] != fb["is_tester"]:
                    continue
                if fa["vol"] and fb["vol"] and fa["vol"] != fb["vol"]:
                    continue
                if fa["wt"] and fb["wt"] and fa["wt"] != fb["wt"]:
                    continue
                if fa["scr"] and fb["scr"] and fa["scr"] != fb["scr"]:
                    continue
                if fa["stor"] and fb["stor"] and fa["stor"] != fb["stor"]:
                    continue
                if fa["pow"] and fb["pow"] and fa["pow"] != fb["pow"]:
                    continue
                if fa["conc"] and fb["conc"] and fa["conc"] != fb["conc"]:
                    continue
                if fa["gender"] and fb["gender"] and fa["gender"] != fb["gender"]:
                    continue
                if fa["rubro"] == "Perfumería & Farmacia" and bool(fa["vol"]) != bool(fb["vol"]):
                    continue
                if fa["brand"] and fb["brand"] and fa["brand"] not in fb["brand"] and fb["brand"] not in fa["brand"]:
                    continue
                if fa["variants"] != fb["variants"]:
                    continue
                if fa["models"] and fb["models"]:
                    shared_m = fa["models"] & fb["models"]
                    if not shared_m or (fa["models"] - fb["models"] and fb["models"] - fa["models"]):
                        continue
                ratio = max(fa["price"], fb["price"]) / min(fa["price"], fb["price"])
                if ratio > 3.2:
                    continue
                inter_set = fa["tokens"] & fb["tokens"]
                inter = len(inter_set)
                if inter < 2:
                    continue
                dice = (2.0 * inter) / (len(fa["tokens"]) + len(fb["tokens"]))
                shared_model = bool(inter_set & fa["models"])
                ok_match = (
                    (inter >= 3 and dice >= 0.66)
                    or (inter >= 2 and shared_model and dice >= 0.58 and bool(fa["brand"] and (fa["brand"] == fb["brand"] or fa["brand"] in fb["tokens"])))
                    or (fa["rubro"] == "Perfumería & Farmacia" and bool(fa["vol"]) and fa["vol"] == fb["vol"] and inter >= 3 and dice >= 0.60)
                )
                if not ok_match:
                    continue
                prev = peer_best.get(fb["chain"])
                if prev is None or dice > prev[1]:
                    peer_best[fb["chain"]] = (j, round(dice, 3), "smart", fb["price"])

        if not peer_best:
            continue

        peers_sorted = sorted(peer_best.values(), key=lambda x: x[3])
        p_prices = [x[3] for x in peers_sorted]
        pc = len(p_prices)
        mkt_price = p_prices[pc // 2] if pc % 2 == 1 else (p_prices[pc // 2 - 1] + p_prices[pc // 2]) / 2.0
        mkt_disc = round(((mkt_price - fa["price"]) / mkt_price) * 100.0, 1) if mkt_price > 0 else 0.0
        has_ean = any(x[2] == "ean" for x in peers_sorted)
        best_score = max(x[1] for x in peers_sorted)

        is_mkt_deal = False
        if fa["in_stock"] and not fa["is_outlet"]:
            if pc >= 2 and mkt_disc >= 15.0:
                is_mkt_deal = True
            elif pc == 1 and mkt_disc >= 20.0 and (has_ean or best_score >= 0.72):
                is_mkt_deal = True

        p_obj = products[i]
        is_hid_deal = is_mkt_deal and float(p_obj.get("discount_pct") or 0) < 15.0

        peers_out = []
        for idx_other, _, mtype, other_price in peers_sorted[:5]:
            other = products[idx_other]
            if not p_obj.get("image_url") and other.get("image_url"):
                p_obj["image_url"] = other["image_url"]
            diff_pct = round(((other_price - fa["price"]) / fa["price"]) * 100.0, 1) if fa["price"] > 0 else 0.0
            peers_out.append({
                "store_id": other["store_id"], "store_name": other["store_name"],
                "name": other["name"], "price": other_price, "url": other["url"],
                "diff_pct": diff_pct, "match_type": mtype,
            })

        p_obj["market_price"] = round(mkt_price, 2)
        p_obj["market_min_price"] = round(p_prices[0], 2)
        p_obj["market_max_price"] = round(p_prices[-1], 2)
        p_obj["market_discount_pct"] = mkt_disc
        p_obj["market_peers_count"] = pc
        p_obj["market_match_type"] = "ean" if has_ean else "smart"
        p_obj["market_peers"] = peers_out
        p_obj["is_market_deal"] = is_mkt_deal
        p_obj["is_hidden_deal"] = is_hid_deal

        matched_total += 1
        if is_mkt_deal:
            market_deals += 1
        if is_hid_deal:
            hidden_deals += 1

    print(f"  Comparador listo en {round(time.monotonic() - t0, 2)}s: {matched_total} comparados | {market_deals} ofertas reales ({hidden_deals} ocultas)", flush=True)
    return matched_total, market_deals, hidden_deals


def send_telegram_alerts(products: List[Dict[str, Any]], env_cfg: Dict[str, str], min_disc: float) -> None:
    token = env_cfg.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = env_cfg.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return
    top = [p for p in products if p.get("in_stock") and (p.get("is_bug") or p.get("is_hidden_deal") or p.get("discount_pct", 0) >= min_disc)]
    top.sort(key=lambda p: (bool(p.get("is_bug")), bool(p.get("is_hidden_deal")), max(p.get("discount_pct", 0), p.get("market_discount_pct", 0))), reverse=True)
    if not top:
        return
    lines = ["🔥 *Monitor de Ofertas — Destacadas*"]
    for p in top[:6]:
        tag = "🔥 BUG" if p.get("is_bug") else ("🕵️ OCULTA" if p.get("is_hidden_deal") else "🏷️ OFERTA")
        pct = round(max(p.get("discount_pct", 0), p.get("market_discount_pct", 0)))
        lines.append(f"{tag} (-{pct}%) *{p['store_name']}*\n{p['name'][:75]}\n💰 $ {int(round(p['current_price'])):,} — {p['url']}".replace(",", "."))
    payload = json.dumps({"chat_id": chat_id, "text": "\n\n".join(lines), "parse_mode": "Markdown", "disable_web_page_preview": True}).encode("utf-8")
    http_request(f"https://api.telegram.org/bot{token}/sendMessage", headers={"Content-Type": "application/json"}, method="POST", body=payload, timeout=10)


def main() -> int:
    parser = argparse.ArgumentParser(description="Escáner Nube del Monitor de Ofertas y Precios")
    parser.add_argument("--stores", default="", help="IDs separados por coma (vacío = todas las habilitadas)")
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--categories", type=int, default=3)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=14)
    parser.add_argument("--bug-threshold", type=float, default=70.0)
    parser.add_argument("--fast", action="store_true")
    args = parser.parse_args()

    env_cfg = load_env_config()
    all_stores = json.loads(STORES_PATH.read_text(encoding="utf-8"))
    if args.stores.strip():
        wanted = {s.strip().lower() for s in args.stores.split(",") if s.strip()}
        targets = [s for s in all_stores if s["id"].lower() in wanted]
    else:
        targets = [s for s in all_stores if s.get("enabled", True)]

    prev_map: Dict[str, Dict[str, Any]] = {}
    prev_stores: Dict[str, Dict[str, Any]] = {}
    if SNAP_JSON_PATH.exists():
        try:
            old_snap = json.loads(SNAP_JSON_PATH.read_text(encoding="utf-8"))
            for p in old_snap.get("products") or []:
                if ":demo-" not in str(p.get("id", "")):
                    prev_map[p["id"]] = p
            for st in old_snap.get("stores") or []:
                prev_stores[st["store_id"]] = st
        except Exception:
            pass

    LOCAL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    hist_store: Dict[str, Dict[str, Any]] = {}
    if HIST_STORE_GZ_PATH.exists():
        try:
            with gzip.open(HIST_STORE_GZ_PATH, "rt", encoding="utf-8") as gz:
                hist_store = json.load(gz)
        except Exception:
            hist_store = {}
    if not hist_store and HIST_STORE_PATH.exists():
        try:
            hist_store = json.loads(HIST_STORE_PATH.read_text(encoding="utf-8"))
        except Exception:
            hist_store = {}

    now_start_dt = datetime.now(timezone.utc)
    active_targets: List[Dict[str, Any]] = []
    skipped_interval: List[Tuple[Dict[str, Any], float]] = []
    explicit_stores = bool(args.stores.strip())
    for s in targets:
        min_int = int(s.get("min_interval_minutes") or 0)
        if min_int > 0 and not explicit_stores:
            pst = prev_stores.get(s["id"])
            last_sc = str((pst or {}).get("last_scan") or "")
            if last_sc:
                try:
                    last_dt = datetime.fromisoformat(last_sc.replace("Z", "+00:00"))
                    elapsed_min = (now_start_dt - last_dt).total_seconds() / 60.0
                    if 0 <= elapsed_min < (min_int - 0.5):
                        skipped_interval.append((s, min_int - elapsed_min))
                        continue
                except Exception:
                    pass
        active_targets.append(s)

    print(f"=== Escaneando {len(active_targets)} tiendas (concurrencia={args.concurrency}, espaciadas={len(skipped_interval)}) ===", flush=True)
    for sk_s, rem_min in skipped_interval:
        print(f"  [CACHED      ] {sk_s['name']:<24} ({sk_s['platform']:<11}) -> próximo escaneo en ~{int(round(rem_min))} min (cada {sk_s['min_interval_minutes']} min)", flush=True)

    t_all = time.monotonic()
    results_by_id: Dict[str, Dict[str, Any]] = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {
            ex.submit(scrape_store, s, args.pages, args.categories, args.timeout, args.fast, env_cfg): s
            for s in active_targets
        }
        for fut in concurrent.futures.as_completed(futs):
            s = futs[fut]
            try:
                res = fut.result(timeout=60)
            except Exception as exc:
                res = {
                    "store_id": s["id"], "name": s["name"], "domain": s["domain"],
                    "rubro": s["rubro"], "platform": s["platform"],
                    "status": "error", "last_error": str(exc)[:140],
                    "duration_sec": 0.0, "items": [],
                }
            results_by_id[s["id"]] = res
            print(f"  [{res['status'].upper():<12}] {s['name']:<24} ({s['platform']:<11}) -> {len(res['items']):>4} prod ({res['duration_sec']}s) {res['last_error'] or ''}", flush=True)

    now = utc_now_iso()
    all_products: List[Dict[str, Any]] = []
    store_counters: Dict[str, Dict[str, int]] = {}

    for sid, res in results_by_id.items():
        items = res.get("items") or []
        offers_cnt = bugs_cnt = 0
        for item in items:
            price = float(item["current_price"])
            raw_list = float(item["list_price"])
            list_p = price if (raw_list > price * 12.0 or raw_list < price) else raw_list
            prev_obj = prev_map.get(item["id"])
            stored = hist_store.get(item["id"])

            if prev_obj:
                old_p = float(prev_obj.get("current_price") or price)
                base_min = float(prev_obj.get("min_price") or price)
                base_max = float(prev_obj.get("max_price") or list_p)
                if stored:
                    base_min = min(base_min, float(stored.get("min_price") or base_min))
                    base_max = max(base_max, float(stored.get("max_price") or base_max))
                min_p = min(base_min, price)
                max_p = max(base_max, price, list_p)
                drop_prev = ((old_p - price) / old_p * 100.0) if old_p > price and old_p > 0 else 0.0
                is_min = (price < base_min) and bool(item["in_stock"])
                hist = list(prev_obj.get("history") or [])
                if stored and len(stored.get("history") or []) > len(hist):
                    hist = list(stored["history"])
                last_hp = float(hist[-1]["price"]) if hist else old_p
                if abs(last_hp - price) >= 100.0 or (last_hp > 0 and abs(last_hp - price) / last_hp * 100.0 >= 1.0):
                    hist.append({"price": price, "date": now})
                hist = compress_price_history(hist, now, 25)
                first_seen = str((stored or {}).get("first_seen_at") or prev_obj.get("first_seen_at") or now)
                prev_det = prev_obj.get("offer_detected_at") or first_seen
                offer_det = now if drop_prev >= 1.0 else str(prev_det)
                seen_cnt = int(prev_obj.get("seen_count") or 1) + 1
                prev_price = old_p if abs(old_p - price) >= 1.0 else list_p
            elif stored:
                s_hist = list(stored.get("history") or [])
                old_p = float(s_hist[-1]["price"]) if s_hist else price
                min_p = min(float(stored.get("min_price") or price), price)
                max_p = max(float(stored.get("max_price") or list_p), price, list_p)
                drop_prev = ((old_p - price) / old_p * 100.0) if old_p > price and old_p > 0 else 0.0
                is_min = (price < float(stored.get("min_price") or price)) and bool(item["in_stock"])
                s_hist.append({"price": price, "date": now})
                hist = compress_price_history(s_hist, now, 25)
                first_seen = str(stored.get("first_seen_at") or now)
                offer_det = now
                seen_cnt = 2
                prev_price = old_p if abs(old_p - price) >= 1.0 else list_p
            else:
                min_p = price
                max_p = max(price, list_p)
                drop_prev = 0.0
                is_min = (list_p > price * 2.0) and bool(item["in_stock"])
                hist = ([{"price": list_p, "date": now}] if list_p > price else []) + [{"price": price, "date": now}]
                first_seen = offer_det = now
                seen_cnt = 1
                prev_price = list_p if list_p > price else None

            disc_list = ((list_p - price) / list_p * 100.0) if list_p > price else 0.0
            disc = round(max(disc_list, drop_prev), 1)
            is_bug = bool(item["in_stock"]) and (disc >= args.bug_threshold or drop_prev >= args.bug_threshold)
            if item["in_stock"] and disc >= 35.0:
                offers_cnt += 1
            if is_bug:
                bugs_cnt += 1

            hist_store[item["id"]] = {"first_seen_at": first_seen, "min_price": min_p, "max_price": max_p, "history": hist}
            all_products.append({
                **item,
                "current_price": price, "list_price": list_p, "prev_price": prev_price,
                "min_price": min_p, "max_price": max_p, "discount_pct": disc,
                "drop_vs_prev_pct": round(drop_prev, 1), "is_bug": is_bug,
                "is_min_record": is_min, "in_stock": bool(item["in_stock"]),
                "is_active": bool(item["in_stock"]), "seen_count": seen_cnt,
                "first_seen_at": first_seen, "offer_detected_at": offer_det,
                "updated_at": now, "history": hist,
                "market_price": None, "market_min_price": None, "market_max_price": None,
                "market_discount_pct": 0.0, "market_peers_count": 0, "market_match_type": "",
                "market_peers": [], "is_market_deal": False, "is_hidden_deal": False,
            })
        store_counters[sid] = {"products": len(items), "offers": offers_cnt, "bugs": bugs_cnt}

    # Preserve prior items for non-replaced active stores or mark recently vanished offers as expired (24h)
    fresh_ids = {p["id"] for p in all_products}
    replaced_stores = {sid for sid, r in results_by_id.items() if r.get("items")}
    active_store_ids = {s["id"] for s in all_stores if s.get("enabled", True)}
    cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)

    for pid, prev_p in prev_map.items():
        if pid in fresh_ids:
            continue
        if prev_p.get("store_id") not in active_store_ids:
            continue
        p_copy = dict(prev_p)
        p_copy.setdefault("ean", "")
        p_copy.setdefault("offer_detected_at", p_copy.get("first_seen_at") or now)
        p_copy["market_price"] = None
        p_copy["market_min_price"] = None
        p_copy["market_max_price"] = None
        p_copy["market_discount_pct"] = 0.0
        p_copy["market_peers_count"] = 0
        p_copy["market_match_type"] = ""
        p_copy["market_peers"] = []
        p_copy["is_market_deal"] = False
        p_copy["is_hidden_deal"] = False
        if p_copy.get("store_id") not in replaced_stores:
            p_copy.setdefault("is_active", bool(p_copy.get("in_stock", True)))
            all_products.append(p_copy)
        else:
            try:
                dt_str = str(p_copy.get("updated_at") or "").replace("Z", "+00:00")
                last_dt = datetime.fromisoformat(dt_str)
                if last_dt >= cutoff_24h and (float(p_copy.get("discount_pct") or 0) >= 20.0 or bool(prev_p.get("is_market_deal"))):
                    p_copy["in_stock"] = False
                    p_copy["is_active"] = False
                    all_products.append(p_copy)
            except Exception:
                pass

    matched_total, _, _ = run_market_comparison(all_products)

    items_priority = sorted(
        [p for p in all_products if p["rubro"] in PRIORITY_RUBROS or p["store_id"] in PRIORITY_STORES or "OUTLET" in str(p.get("promo_text", "")) or p.get("is_market_deal")],
        key=lambda p: (-max(float(p["discount_pct"]), float(p["market_discount_pct"])), float(p["current_price"])),
    )
    items_other = sorted(
        [
            p for p in all_products
            if p["rubro"] not in PRIORITY_RUBROS and p["store_id"] not in PRIORITY_STORES
            and "OUTLET" not in str(p.get("promo_text", "")) and not p.get("is_market_deal")
            and (float(p["discount_pct"]) >= 5.0 or int(p.get("market_peers_count") or 0) >= 2)
        ],
        key=lambda p: (not p["is_bug"], -max(float(p["discount_pct"]), float(p["market_discount_pct"])), float(p["current_price"])),
    )[:6500]

    kept = sorted(
        items_priority + items_other,
        key=lambda p: (not p["is_bug"], not p["is_hidden_deal"], -max(float(p["discount_pct"]), float(p["market_discount_pct"]))),
    )
    if not kept:
        print("No se obtuvieron productos. No se sobrescribió snapshot.json.", flush=True)
        return 1

    stores_out = []
    for s in all_stores:
        r = results_by_id.get(s["id"])
        c = store_counters.get(s["id"])
        if not r and s["id"] in prev_stores:
            stores_out.append(prev_stores[s["id"]])
            continue
        stores_out.append({
            "store_id": s["id"], "name": s["name"], "domain": s["domain"],
            "rubro": s["rubro"], "platform": s["platform"],
            "enabled": 1 if s.get("enabled", True) else 0,
            "status": r["status"] if r else "idle",
            "last_scan": now if r else None,
            "products_count": c["products"] if c else 0,
            "offers_count": c["offers"] if c else 0,
            "bugs_count": c["bugs"] if c else 0,
            "duration_sec": r["duration_sec"] if r else 0.0,
            "last_error": r["last_error"] if r else None,
        })

    active_kept = [p for p in kept if p["in_stock"] and p.get("is_active", True)]
    bugs_list = [p for p in active_kept if p["is_bug"]]
    mins_list = [p for p in active_kept if p["is_min_record"]]
    mkt_list = [p for p in active_kept if p["is_market_deal"]]
    hid_list = [p for p in active_kept if p["is_hidden_deal"]]
    radar = (
        bugs_list[:12]
        + sorted([p for p in hid_list if not p["is_bug"]], key=lambda x: -x["market_discount_pct"])[:10]
        + [p for p in active_kept if not p["is_bug"] and not p["is_hidden_deal"] and (p["discount_pct"] >= 50.0 or p["market_discount_pct"] >= 25.0)][:10]
    )[:28] or active_kept[:12]

    snapshot = {
        "generated_at": now,
        "mode": "static",
        "summary": {
            "total_products": len(kept),
            "bugs_count": len(bugs_list),
            "min_records_count": len(mins_list),
            "market_deals_count": len(mkt_list),
            "hidden_deals_count": len(hid_list),
            "compared_count": matched_total,
            "stores_count": sum(1 for st in stores_out if st.get("enabled") == 1),
            "last_sync": now,
        },
        "stores": stores_out,
        "radar": radar,
        "products": kept,
    }

    serialized = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    # Strict leak check before writing public web artifacts
    for forbidden in ("ELECTROZONE_PASSWORD", "TELEGRAM_BOT_TOKEN", "C:\\Users\\", "C:/Users/"):
        if forbidden in serialized:
            raise RuntimeError(f"Se bloqueó escritura por seguridad (dato local detectado: {forbidden})")

    SNAP_JSON_PATH.write_text(serialized, encoding="utf-8")
    SNAP_INLINE_PATH.write_text(f"window.__INITIAL_SNAPSHOT__ = {serialized};\n", encoding="utf-8")

    for kp in kept:
        if kp["id"] not in hist_store:
            hist_store[kp["id"]] = {
                "first_seen_at": kp["first_seen_at"],
                "min_price": kp["min_price"],
                "max_price": kp["max_price"],
                "history": kp["history"],
            }
    hs_bytes = json.dumps(hist_store, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    HIST_STORE_PATH.write_bytes(hs_bytes)
    with gzip.open(HIST_STORE_GZ_PATH, "wb", compresslevel=6) as gz:
        gz.write(hs_bytes)

    try:
        send_telegram_alerts(active_kept, env_cfg, float(env_cfg.get("ALERT_MIN_DISCOUNT", "50")))
    except Exception:
        pass

    print(
        f"=== LISTO en {round(time.monotonic() - t_all, 1)}s: {len(kept)} productos ({len(active_kept)} vigentes, {len(bugs_list)} bugs >=70%, {len(mkt_list)} ofertas reales, {len(hid_list)} ocultas) ===",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
