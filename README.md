# 📊 Monitor de Ofertas y Precios (VTEX & Shopify)

Bot en Python + página web propia para monitorear precios, detectar ofertas destacadas, **mínimos históricos** y posibles **bugs / errores de precio (≥ 70% OFF)** en 65 tiendas de Argentina agrupadas en 9 rubros.

Funciona en **dos modos** sin cambiar código:
1. **Modo Local / En Vivo (tu PC con Windows o servidor)**: FastAPI + SQLite + Consola SSE en tiempo real + re-escaneo por tienda + alertas por navegador y Telegram.
2. **Modo Nube 100% Gratis (GitHub Pages / Cloudflare Pages)**: GitHub Actions corre el bot Python cada 30 minutos, envía alertas a Telegram y publica la web estática con `web/data/snapshot.json` a costo \$0/mes.

---

## 🚀 Opción 1: Usarlo ya mismo en tu PC (Windows)

### 1. Instalar Python 3.12 (solo la primera vez)
Abrí PowerShell y ejecutá:
```powershell
winget install -e --id Python.Python.3.12
```
*(O descargalo desde https://www.python.org/downloads/ marcando **"Add python.exe to PATH"**).*

### 2. Iniciar todo con 1 clic
Hacé doble clic en **`iniciar_monitor.bat`**.
Automáticamente:
- Crea el entorno virtual `.venv` e instala las dependencias.
- Carga una muestra inicial para que veas la web funcionando al instante.
- Abre tu navegador en `http://127.0.0.1:8000` y comienza a escanear tiendas reales en segundo plano.

### Comandos útiles del bot por consola
```powershell
# Ejecutar un escaneo único de todas las tiendas habilitadas
.venv\Scripts\python.exe monitor.py --once

# Escanear solo algunas tiendas puntuales (ideal para pruebas rápidas)
.venv\Scripts\python.exe monitor.py --once --stores fravega,dexter,carrefour

# Escanear y actualizar también el archivo estático web/data/snapshot.json
.venv\Scripts\python.exe monitor.py --once --export-static

# Probar el envío de alertas a Telegram
.venv\Scripts\python.exe monitor.py --test-telegram
```

---

## 🌐 Opción 2: Tener tu link público `https://...` (celular / otras PCs / amigos) 100% GRATIS y PRIVADO

La carpeta `web/` y el archivo `web_para_publicar.zip` contienen **ÚNICAMENTE** el catálogo público de ofertas (HTML/CSS/JS + `snapshot.json`). **NO incluyen tu nombre de usuario, rutas de tu PC, tu IP, `.env` ni tokens privados.**

### A) Link público instantáneo (10 segundos, sin instalar nada)
1. Ejecutá `armar_paquete_web.bat` (genera `web_para_publicar.zip` verificado sin datos privados).
2. Entrá a **Netlify Drop** (`https://app.netlify.com/drop`) o **Cloudflare Pages** (`https://dash.cloudflare.com` → *Workers & Pages* → *Create* → *Pages* → *Direct Upload*).
3. Arrastrá la carpeta `web/` o el archivo `web_para_publicar.zip`.
4. ¡Listo! Te entrega un link público `https://...pages.dev` o `https://...netlify.app` que podés abrir en cualquier celular o compartir por WhatsApp sin exponer nada tuyo.

### B) Link público que se actualiza SOLO cada 30 min (sin usar tu PC ni tu IP)
Este proyecto ya trae `.gitignore` (para nunca subir `.env` ni tu base local) y el flujo automático `.github/workflows/update_offers.yml`:

1. Creá un repositorio en GitHub y subí esta carpeta.
2. En GitHub, entrá a **Settings → Pages → Build and deployment → Source** y elegí **GitHub Actions**.
3. *(Opcional, para alertas a Telegram)* En **Settings → Secrets and variables → Actions**, agregá:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
4. Entrá a la pestaña **Actions → Actualizar Ofertas y Publicar Web Gratis → Run workflow**.

¡Listo! Cada 30 minutos GitHub escanea las tiendas desde servidores de la nube (protegiendo tu IP de casa), te avisa por Telegram si sale un 🔥 bug y actualiza tu web pública.

---

## 📲 Cómo configurar alertas por Telegram (opcional)

1. En Telegram buscá a **`@BotFather`**, mandale `/newbot` y seguí los pasos: te dará tu **`TELEGRAM_BOT_TOKEN`**.
2. Mandale un mensaje a tu bot nuevo (por ejemplo `"hola"`).
3. Buscá a **`@userinfobot`** en Telegram para ver tu número de **`TELEGRAM_CHAT_ID`** (o el ID de un grupo/canal donde agregues al bot).
4. Pegá ambos valores en tu archivo `.env` (o en GitHub Secrets si usás la nube) y presioná **`📲 Probar Notificación`** en la web.

---

## 🏪 Cómo agregar o sacar tiendas (`tiendas.json`)

Editá `tiendas.json`. Cada tienda tiene este formato:
```json
{
  "id": "mitienda",
  "name": "Mi Tienda",
  "domain": "www.mitienda.com.ar",
  "platform": "vtex",
  "rubro": "Tecnología & Electro",
  "enabled": true
}
```
- `platform`: soporta `"vtex"` (API pública `/api/catalog_system/pub/products/search`) y `"shopify"` (`/products.json`).
- Cambiá `"enabled": false` para pausar una tienda sin borrarla.

---

## ⚙️ Parámetros principales (`.env`)
- `ALERT_MIN_DISCOUNT=45`: descuento mínimo (%) para disparar alerta.
- `BUG_MIN_DISCOUNT=70`: caída mínima (%) para marcar 🔥 **Posible Bug / Chollo**.
- `MAX_CONCURRENT_STORES=4` y `REQUEST_DELAY_SEC=0.6`: control de cortesía para no saturar los sitios (si una tienda responde `429` o `403`, el bot la pausa respetuosamente y sigue con la siguiente).
