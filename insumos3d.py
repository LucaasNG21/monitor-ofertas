"""Catálogo HTML compartido por los dos escáneres, sin dependencias externas."""
import re
from html import unescape
from urllib.parse import quote, urljoin


def category_urls(store):
    for category in ("Ofertas", "Filamentos Bambu Lab", "Filamentos Otras Marcas",
                     "Impresoras 3D", "Repuestos & Upgrades (FDM)", "Resina (MSLA@!SLA)",
                     "Robótica & Arduino", "Muebles & Organizadores"):
        yield f"https://{store['domain']}/Producto/Categoria/{quote(category, safe='()!')}"


def parse_products(store, body):
    base = "https://" + store["domain"]
    for card in re.split(r'(?=<div\b[^>]*\bdata-clave=")', body)[1:]:
        attrs = dict(re.findall(r'data-([\w-]+)="([^"]*)"', card.partition(">")[0]))
        pid = attrs.get("clave", "")
        name = unescape(attrs.get("nombre", "")).strip()
        price_text = attrs.get("precio", "")
        link = re.search(r'href="(/Producto/[^"]+)"', card)
        if not (pid.isdigit() and name and link and re.fullmatch(r"\d+(?:\.\d+)?", price_text)):
            continue
        price = round(float(price_text), 2)
        if price < 100:
            continue
        image = re.search(r'<img\s+src="(/img/[^"]+)"', card)
        online = re.search(r'<li class="canal-(\w+)"[^>]*>(?:(?!</li>).)*?>Online<', card, re.S)
        available = online[1] == "hay" if online else attrs.get("sin-stock", "").lower() == "false"
        yield {
            "id": f"{store['id']}:{pid}", "store_id": store["id"], "store_name": store["name"],
            "rubro": store["rubro"], "platform": store["platform"], "name": name,
            "brand": "", "ean": "", "seller": store["name"],
            "url": urljoin(base, unescape(link[1])),
            "image_url": urljoin(base, unescape(image[1])) if image else "",
            "current_price": price, "list_price": price, "in_stock": available,
            "sizes": [], "promo_text": "",
        }
