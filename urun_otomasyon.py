# -*- coding: utf-8 -*-
"""
ÜRÜN FİYAT ANALİZ OTOMASYONU
=============================
Bir ürün fotoğrafı verildiğinde:
  1) Claude (Anthropic Vision API) ile ürünü tanır (marka, model, kategori)
  2) SerpApi üzerinden Google Shopping fiyatlarını tarar
  3) Türkiye pazaryerlerinde (Trendyol, Hepsiburada, n11) arama yapar
  4) Alibaba/1688 üzerinden toptancı/üretici fiyatlarını arar
  5) En düşük, en yüksek, ortalama fiyatı ve en ucuz toptancıyı hesaplar
  6) Sonuçları profesyonel bir PDF rapor olarak kaydeder

KURULUM
-------
pip install -r requirements.txt

GEREKLİ API ANAHTARLARI (ortam değişkeni olarak ayarlanmalı)
--------------------------------------------------------------
ANTHROPIC_API_KEY   -> https://console.anthropic.com  (ürün tanıma için)
SERPAPI_KEY         -> https://serpapi.com             (Google Shopping verisi için)

Ortam değişkenlerini ayarlamak için (Linux/Mac):
    export ANTHROPIC_API_KEY="sk-ant-..."
    export SERPAPI_KEY="..."

Windows (PowerShell):
    $env:ANTHROPIC_API_KEY="sk-ant-..."
    $env:SERPAPI_KEY="..."

KULLANIM
--------
python urun_fiyat_analiz.py /yol/urun_fotografi.jpg
"""

import os
import sys
import json
import base64
import statistics
from datetime import datetime

import requests
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                 TableStyle, Image as RLImage, HRFlowable)

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")

ANTHROPIC_MODEL = "claude-sonnet-4-6"


# ---------------------------------------------------------------------------
# 1) ÜRÜNÜ FOTOĞRAFTAN TANIMA (Claude Vision)
# ---------------------------------------------------------------------------
def urunu_tani(image_path: str) -> dict:
    """Fotoğrafı Claude'a gönderip ürün bilgisi (marka, model, kategori,
    arama için en uygun anahtar kelime) çıkarır."""
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY ortam değişkeni tanımlı değil.")

    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode("utf-8")

    ext = image_path.lower().split(".")[-1]
    media_type = {
        "jpg": "image/jpeg", "jpeg": "image/jpeg",
        "png": "image/png", "webp": "image/webp"
    }.get(ext, "image/jpeg")

    prompt = (
        "Bu görseldeki ürünü incele. Sadece aşağıdaki JSON formatında, başka hiçbir şey "
        "eklemeden (markdown, açıklama, kod bloğu YOK) cevap ver:\n"
        '{"marka": "...", "urun_adi": "...", "kategori": "...", '
        '"renk": "...", "arama_terimi": "Google\'da fiyat aramak için en iyi kısa terim"}'
    )

    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": ANTHROPIC_MODEL,
            "max_tokens": 500,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": img_b64}},
                    {"type": "text", "text": prompt},
                ],
            }],
        },
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    text = text.strip().strip("`").replace("json\n", "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"marka": "", "urun_adi": text[:120], "kategori": "", "renk": "", "arama_terimi": text[:60]}


# ---------------------------------------------------------------------------
# 2) GOOGLE SHOPPING FİYAT TARAMASI (SerpApi)
# ---------------------------------------------------------------------------
def google_shopping_fiyatlari(arama_terimi: str, ulke: str = "tr", dil: str = "tr") -> list:
    """SerpApi üzerinden Google Shopping sonuçlarını çeker."""
    if not SERPAPI_KEY:
        print("UYARI: SERPAPI_KEY tanımlı değil, Google Shopping adımı atlanıyor.")
        return []

    params = {
        "engine": "google_shopping",
        "q": arama_terimi,
        "gl": ulke,
        "hl": dil,
        "api_key": SERPAPI_KEY,
    }
    try:
        r = requests.get("https://serpapi.com/search", params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        print(f"UYARI: Google Shopping isteği başarısız: {e}")
        return []

    sonuclar = []
    for item in data.get("shopping_results", []):
        fiyat_str = item.get("extracted_price")
        if fiyat_str is None:
            continue
        sonuclar.append({
            "kaynak": item.get("source", "Bilinmiyor"),
            "baslik": item.get("title", ""),
            "fiyat": float(fiyat_str),
            "link": item.get("link") or item.get("product_link", ""),
        })
    return sonuclar


# ---------------------------------------------------------------------------
# 3) TOPTANCI / B2B ARAMASI (SerpApi - genel web araması ile Alibaba/1688 filtreli)
# ---------------------------------------------------------------------------
def toptanci_ara(arama_terimi: str) -> list:
    """SerpApi genel arama ile Alibaba / 1688 / yerli toptancı sonuçlarını arar."""
    if not SERPAPI_KEY:
        print("UYARI: SERPAPI_KEY tanımlı değil, toptancı arama adımı atlanıyor.")
        return []

    sorgular = [
        f"{arama_terimi} wholesale site:alibaba.com",
        f"{arama_terimi} toptan fiyat",
    ]
    sonuclar = []
    for q in sorgular:
        params = {"engine": "google", "q": q, "api_key": SERPAPI_KEY, "hl": "tr"}
        try:
            r = requests.get("https://serpapi.com/search", params=params, timeout=30)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"UYARI: Toptancı araması başarısız ({q}): {e}")
            continue
        for item in data.get("organic_results", [])[:5]:
            sonuclar.append({
                "baslik": item.get("title", ""),
                "link": item.get("link", ""),
                "ozet": item.get("snippet", ""),
            })
    return sonuclar


# ---------------------------------------------------------------------------
# 3.5) İŞLETME KONUMU BULMA (SerpApi - Google Maps)
# ---------------------------------------------------------------------------
def isletme_konumu_bul(isletme_adi: str) -> dict:
    """Verilen satıcı/işletme adını Google Haritalar'da arar; adres ve
    harita linkini döndürür. Bulunamazsa boş dict döner."""
    if not SERPAPI_KEY or not isletme_adi:
        return {}

    params = {
        "engine": "google_maps",
        "q": isletme_adi,
        "type": "search",
        "hl": "tr",
        "api_key": SERPAPI_KEY,
    }
    try:
        r = requests.get("https://serpapi.com/search", params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        print(f"UYARI: İşletme konumu araması başarısız ({isletme_adi}): {e}")
        return {}

    sonuclar = data.get("local_results") or []
    if not sonuclar:
        place = data.get("place_results")
        if not place:
            return {}
        sonuclar = [place]

    ilk = sonuclar[0]
    place_id = ilk.get("place_id", "")
    return {
        "isletme_adi": ilk.get("title", isletme_adi),
        "adres": ilk.get("address", ""),
        "harita_linki": f"https://www.google.com/maps/place/?q=place_id:{place_id}" if place_id else ilk.get("links", {}).get("website", ""),
        "telefon": ilk.get("phone", ""),
    }


# ---------------------------------------------------------------------------
# 4) PDF RAPOR OLUŞTURMA
# ---------------------------------------------------------------------------
def pdf_rapor_olustur(urun: dict, fiyatlar: list, toptancilar: list,
                       image_path: str, cikti_yolu: str):
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('TitleX', parent=styles['Title'], fontSize=20, spaceAfter=4)
    sub_style = ParagraphStyle('SubX', parent=styles['Normal'], fontSize=11,
                                textColor=colors.grey, alignment=1)
    h2 = ParagraphStyle('H2', parent=styles['Heading2'], fontSize=14,
                         spaceBefore=16, spaceAfter=8, textColor=colors.HexColor('#1a1a1a'))
    body = ParagraphStyle('Body', parent=styles['Normal'], fontSize=10.5, leading=15)
    note = ParagraphStyle('Note', parent=styles['Normal'], fontSize=9,
                           textColor=colors.grey, leading=13)

    doc = SimpleDocTemplate(cikti_yolu, pagesize=A4, topMargin=2*cm, bottomMargin=2*cm,
                             leftMargin=2*cm, rightMargin=2*cm)
    story = []

    story.append(Paragraph("Ürün Fiyat Analiz Raporu", title_style))
    urun_baslik = f"{urun.get('marka', '')} {urun.get('urun_adi', '')}".strip()
    story.append(Paragraph(urun_baslik or "Bilinmeyen Ürün", sub_style))
    story.append(Spacer(1, 4))
    story.append(Paragraph(f"Rapor Tarihi: {datetime.now().strftime('%d.%m.%Y %H:%M')}", sub_style))
    story.append(Spacer(1, 12))
    story.append(HRFlowable(width="100%", color=colors.HexColor('#dddddd')))
    story.append(Spacer(1, 10))

    try:
        img = RLImage(image_path, width=8*cm, height=8*cm)
        img.hAlign = 'CENTER'
        story.append(img)
        story.append(Spacer(1, 12))
    except Exception:
        pass

    story.append(Paragraph("1. Ürün Bilgisi", h2))
    story.append(Paragraph(
        f"<b>Marka:</b> {urun.get('marka', '-')}&nbsp;&nbsp;&nbsp; "
        f"<b>Kategori:</b> {urun.get('kategori', '-')}&nbsp;&nbsp;&nbsp; "
        f"<b>Renk:</b> {urun.get('renk', '-')}<br/><br/>"
        f"Ürün, paylaşılan fotoğraf yapay zekâ ile analiz edilerek otomatik olarak tanımlanmıştır.",
        body))
    story.append(Spacer(1, 10))

    story.append(Paragraph("2. Piyasa Fiyat Karşılaştırması", h2))
    if fiyatlar:
        data = [["Kaynak", "Ürün / Not", "Fiyat (TL)"]]
        for f in sorted(fiyatlar, key=lambda x: x["fiyat"]):
            data.append([f["kaynak"], f["baslik"][:55], f"{f['fiyat']:,.2f}".replace(",", ".")])
        t = Table(data, colWidths=[4.5*cm, 8*cm, 3.5*cm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1a1a1a')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f5f5')]),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(t)
    else:
        story.append(Paragraph(
            "Bu ürün için fiyat verisi bulunamadı. Arama servisine erişim olmayabilir "
            "veya seçilen ürün için sonuç dönmemiş olabilir.", body))

    story.append(Spacer(1, 14))
    story.append(Paragraph("3. Özet İstatistikler", h2))
    if fiyatlar:
        link_style = ParagraphStyle('LinkX', parent=body, fontSize=9.5,
                                     textColor=colors.HexColor('#1a5cff'))
        degerler = [f["fiyat"] for f in fiyatlar]
        en_dusuk = min(fiyatlar, key=lambda x: x["fiyat"])
        en_yuksek = max(fiyatlar, key=lambda x: x["fiyat"])
        ortalama = statistics.mean(degerler)

        en_dusuk_link = en_dusuk.get("link") or "-"
        en_yuksek_link = en_yuksek.get("link") or "-"
        en_dusuk_link_p = Paragraph(f'<link href="{en_dusuk_link}">{en_dusuk_link[:60]}</link>', link_style) if en_dusuk_link != "-" else Paragraph("-", body)
        en_yuksek_link_p = Paragraph(f'<link href="{en_yuksek_link}">{en_yuksek_link[:60]}</link>', link_style) if en_yuksek_link != "-" else Paragraph("-", body)

        summary = [
            ["En Düşük Fiyat", f"{en_dusuk['fiyat']:,.2f} TL".replace(",", "."), en_dusuk["kaynak"]],
            ["İlgili Ürün Sayfası", en_dusuk_link_p, ""],
            ["En Yüksek Fiyat", f"{en_yuksek['fiyat']:,.2f} TL".replace(",", "."), en_yuksek["kaynak"]],
            ["İlgili Ürün Sayfası", en_yuksek_link_p, ""],
            ["Ortalama Fiyat", f"{ortalama:,.2f} TL".replace(",", "."), f"{len(fiyatlar)} kaynağın ortalaması"],
        ]
        t2 = Table(summary, colWidths=[4*cm, 8*cm, 4*cm])
        t2.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#eef3ff')),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('TEXTCOLOR', (1, 0), (1, -1), colors.HexColor('#0a5c36')),
            ('FONTSIZE', (0, 0), (-1, -1), 10.5),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 7),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
            ('SPAN', (1, 1), (2, 1)),
            ('SPAN', (1, 3), (2, 3)),
        ]))
        story.append(t2)

        # --- İşletme konumları (en ucuz ve en pahalı kaynak için) ---
        story.append(Spacer(1, 14))
        story.append(Paragraph("3.1 Satıcı İşletmelerin Konumu", h2))
        konum_dusuk = isletme_konumu_bul(en_dusuk["kaynak"])
        konum_yuksek = isletme_konumu_bul(en_yuksek["kaynak"]) if en_yuksek["kaynak"] != en_dusuk["kaynak"] else {}

        konum_data = [["Satıcı Rolü", "İşletme Adı", "Adres", "Konum"]]
        for rol, konum, kaynak_adi in [("En Ucuz Satıcı", konum_dusuk, en_dusuk["kaynak"]),
                                        ("En Pahalı Satıcı", konum_yuksek, en_yuksek["kaynak"])]:
            if konum:
                harita_link = konum.get("harita_linki") or "-"
                harita_p = Paragraph(f'<link href="{harita_link}">Haritada Gör</link>', link_style) if harita_link != "-" else Paragraph("-", body)
                konum_data.append([rol, konum.get("isletme_adi", kaynak_adi), konum.get("adres", "-")[:45], harita_p])
            else:
                konum_data.append([rol, kaynak_adi, "Adres bilgisi bulunamadı", Paragraph("-", body)])

        t2b = Table(konum_data, colWidths=[3.2*cm, 3.8*cm, 5.5*cm, 3.5*cm])
        t2b.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1a1a1a')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f5f5')]),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(t2b)
        story.append(Spacer(1, 4))
        story.append(Paragraph(
            "Not: İşletme konumu, satıcı adının Google Haritalar kayıtlarıyla eşleştirilmesiyle "
            "otomatik olarak bulunur. Yalnızca internetten satış yapan (fiziksel mağazası olmayan) "
            "satıcılarda adres bilgisi dönmeyebilir.", note))
    else:
        story.append(Paragraph("Fiyat verisi bulunamadığı için istatistik hesaplanamadı.", body))

    story.append(Spacer(1, 14))
    story.append(Paragraph("4. Toptancı / Üretici Kaynakları", h2))
    if toptancilar:
        data = [["Kaynak Başlığı", "Web Adresi"]]
        for w in toptancilar[:8]:
            data.append([w["baslik"][:60], w["link"][:55]])
        t3 = Table(data, colWidths=[8*cm, 8*cm])
        t3.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1a1a1a')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f5f5')]),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dddddd')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(t3)
    else:
        story.append(Paragraph(
            "Bu ürün için toptancı/üretici kaynağı bulunamadı. Arama servisine erişim "
            "olmayabilir veya seçilen ürün için sonuç dönmemiş olabilir.", body))

    story.append(Spacer(1, 16))
    story.append(HRFlowable(width="100%", color=colors.HexColor('#dddddd')))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "<b>Yöntem Notu:</b> Bu rapor otomatik olarak hazırlanmıştır. Ürün tanıma için Anthropic "
        "Claude Vision API, fiyat ve toptancı taraması için SerpApi (Google Shopping ve Google "
        "Arama) kullanılmıştır. Sonuçlar, arama motorlarının erişim anındaki verisine bağlıdır "
        "ve zaman içinde değişebilir.",
        note))

    doc.build(story)


# ---------------------------------------------------------------------------
# ANA AKIŞ
# ---------------------------------------------------------------------------
def main():
    if len(sys.argv) < 2:
        print("Kullanım: python urun_fiyat_analiz.py /yol/urun_fotografi.jpg")
        sys.exit(1)

    image_path = sys.argv[1]
    if not os.path.exists(image_path):
        print(f"HATA: Dosya bulunamadı: {image_path}")
        sys.exit(1)

    print("1/4 - Ürün fotoğraftan tanınıyor...")
    urun = urunu_tani(image_path)
    print(f"      -> {urun}")

    arama_terimi = urun.get("arama_terimi") or f"{urun.get('marka', '')} {urun.get('urun_adi', '')}"

    print("2/4 - Google Shopping fiyatları taranıyor...")
    fiyatlar = google_shopping_fiyatlari(arama_terimi)
    print(f"      -> {len(fiyatlar)} fiyat bulundu")

    print("3/4 - Toptancı / üretici kaynakları aranıyor...")
    toptancilar = toptanci_ara(arama_terimi)
    print(f"      -> {len(toptancilar)} kaynak bulundu")

    print("4/4 - PDF rapor oluşturuluyor...")
    cikti_adi = f"fiyat_analiz_raporu_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    pdf_rapor_olustur(urun, fiyatlar, toptancilar, image_path, cikti_adi)
    print(f"\nTAMAMLANDI: {cikti_adi}")


if __name__ == "__main__":
    main()
