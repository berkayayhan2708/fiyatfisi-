# -*- coding: utf-8 -*-
"""iyzico ödeme entegrasyonu.

iyzico'nun resmi Python SDK'sını kullanır: pip install iyzipay

Sandbox (test) ortamı için iyzico'nun merchant panelinden alacağınız
test API key / secret key'leri .env dosyasına yazmanız yeterli;
canlıya geçerken sadece IYZICO_BASE_URL'i ve anahtarları değiştirmeniz gerekir.

Bu modül "Checkout Form" (iyzico'nun barındırdığı ödeme sayfası) yöntemini
kullanır: kullanıcıyı kart bilgisi formuna kendi sunucunuzda tutmanıza gerek
kalmaz, iyzico'nun ürettiği bir checkoutFormContent / paymentPageUrl
döndürülür, siz bunu kendi arayüzünüzde gösterirsiniz.
"""

import os
import iyzipay

IYZICO_API_KEY = os.environ.get("IYZICO_API_KEY", "sandbox-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX")
IYZICO_SECRET_KEY = os.environ.get("IYZICO_SECRET_KEY", "sandbox-XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX")
IYZICO_BASE_URL = os.environ.get("IYZICO_BASE_URL", "https://sandboxapi.iyzipay.com")  # canlıda: api.iyzipay.com

_options = {
    "api_key": IYZICO_API_KEY,
    "secret_key": IYZICO_SECRET_KEY,
    "base_url": IYZICO_BASE_URL,
}


def odeme_formu_baslat(conversation_id: str, kullanici, paket_kodu: str, paket: dict, callback_url: str):
    """iyzico Checkout Form başlatır, ödeme sayfası içeriğini döndürür."""

    request_data = {
        "locale": "tr",
        "conversationId": conversation_id,
        "price": str(paket["fiyat_tl"]),
        "paidPrice": str(paket["fiyat_tl"]),
        "currency": "TRY",
        "basketId": f"sepet_{conversation_id}",
        "paymentGroup": "PRODUCT",
        "callbackUrl": callback_url,
        "enabledInstallments": [1, 2, 3],
        "buyer": {
            "id": str(kullanici.id),
            "name": (kullanici.ad_soyad or "Müşteri").split(" ")[0],
            "surname": (kullanici.ad_soyad or "Müşteri").split(" ")[-1],
            "gsmNumber": "+905000000000",
            "email": kullanici.email,
            "identityNumber": "11111111111",  # gerçek kullanımda kullanıcıdan alınmalı
            "registrationAddress": "Belirtilmedi",
            "ip": "85.34.78.112",
            "city": "Istanbul",
            "country": "Turkey",
        },
        "shippingAddress": {
            "contactName": kullanici.ad_soyad or "Müşteri",
            "city": "Istanbul",
            "country": "Turkey",
            "address": "Belirtilmedi",
        },
        "billingAddress": {
            "contactName": kullanici.ad_soyad or "Müşteri",
            "city": "Istanbul",
            "country": "Turkey",
            "address": "Belirtilmedi",
        },
        "basketItems": [
            {
                "id": paket_kodu,
                "name": f"{paket['arama_hakki']} Ürün Arama Paketi",
                "category1": "Dijital Hizmet",
                "itemType": "VIRTUAL",
                "price": str(paket["fiyat_tl"]),
            }
        ],
    }

    checkout_form_initialize = iyzipay.CheckoutFormInitialize()
    raw_result = checkout_form_initialize.create(request_data, _options)
    return raw_result  # JSON string - içinde checkoutFormContent / paymentPageUrl / token bulunur


def odeme_sonucu_dogrula(token: str):
    """Kullanıcı ödeme sayfasından döndükten sonra (callback) token ile
    ödemenin gerçekten başarılı olup olmadığını iyzico'dan doğrular.
    ASLA sadece callback'teki "status=success" parametresine güvenmeyin —
    her zaman bu fonksiyonla sunucu tarafında doğrulayın."""

    request_data = {
        "locale": "tr",
        "token": token,
    }
    checkout_form = iyzipay.CheckoutForm()
    raw_result = checkout_form.retrieve(request_data, _options)
    return raw_result  # JSON string - "paymentStatus": "SUCCESS" kontrol edilmeli
