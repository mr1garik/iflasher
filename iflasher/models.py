"""Понятные названия моделей iPhone по внутреннему идентификатору (ProductType)."""
from __future__ import annotations

from typing import Optional

IPHONE_NAMES = {
    "iPhone9,1": "iPhone 7", "iPhone9,3": "iPhone 7",
    "iPhone9,2": "iPhone 7 Plus", "iPhone9,4": "iPhone 7 Plus",
    "iPhone10,1": "iPhone 8", "iPhone10,4": "iPhone 8",
    "iPhone10,2": "iPhone 8 Plus", "iPhone10,5": "iPhone 8 Plus",
    "iPhone10,3": "iPhone X", "iPhone10,6": "iPhone X",
    "iPhone11,2": "iPhone XS", "iPhone11,4": "iPhone XS Max", "iPhone11,6": "iPhone XS Max",
    "iPhone11,8": "iPhone XR",
    "iPhone12,1": "iPhone 11", "iPhone12,3": "iPhone 11 Pro", "iPhone12,5": "iPhone 11 Pro Max",
    "iPhone12,8": "iPhone SE (2-го поколения)",
    "iPhone13,1": "iPhone 12 mini", "iPhone13,2": "iPhone 12",
    "iPhone13,3": "iPhone 12 Pro", "iPhone13,4": "iPhone 12 Pro Max",
    "iPhone14,4": "iPhone 13 mini", "iPhone14,5": "iPhone 13",
    "iPhone14,2": "iPhone 13 Pro", "iPhone14,3": "iPhone 13 Pro Max",
    "iPhone14,6": "iPhone SE (3-го поколения)",
    "iPhone14,7": "iPhone 14", "iPhone14,8": "iPhone 14 Plus",
    "iPhone15,2": "iPhone 14 Pro", "iPhone15,3": "iPhone 14 Pro Max",
    "iPhone15,4": "iPhone 15", "iPhone15,5": "iPhone 15 Plus",
    "iPhone16,1": "iPhone 15 Pro", "iPhone16,2": "iPhone 15 Pro Max",
    "iPhone17,3": "iPhone 16", "iPhone17,4": "iPhone 16 Plus",
    "iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max",
    "iPhone17,5": "iPhone 16e",
    "iPhone18,1": "iPhone 17 Pro", "iPhone18,2": "iPhone 17 Pro Max",
    "iPhone18,3": "iPhone 17", "iPhone18,4": "iPhone Air",
}


def model_name(product_type: Optional[str]) -> str:
    if not product_type:
        return "iPhone"
    return IPHONE_NAMES.get(product_type, product_type)


# Соответствие модели → векторная картинка задней панели (каталог iFlasher_iPhone_Catalog).
# Идентификаторы совпадают с именами файлов в iflasher/assets/phones/<id>-light|dark.png.
def phone_art_id(product_type: Optional[str]) -> Optional[str]:
    """Вернуть id картинки iPhone для продукта, подобрав ближайшую модель по корпусу/камере."""
    if not product_type:
        return None
    n = model_name(product_type)
    # Pro-линейки проверяем раньше базовых (их имена содержат те же числа)
    if "18 Pro" in n:
        return "iphone-18-pro"
    if "18" in n:
        return "iphone-18"
    if "17 Pro" in n:
        return "iphone-17-pro"
    if ("17" in n) or ("Air" in n):
        return "iphone-17"
    if "16 Pro" in n:
        return "iphone-16-pro"
    if "16e" in n:
        return "iphone-12-13-14"
    if "16" in n:
        return "iphone-16"
    if "15 Pro" in n or "14 Pro" in n or "13 Pro" in n or "12 Pro" in n:
        return "iphone-14-pro-15-pro"
    if "11 Pro" in n:
        return "iphone-11-pro"
    if any(k in n for k in ("15", "14", "13", "12", "11")):
        return "iphone-12-13-14"
    if ("XS" in n) or ("XR" in n) or ("iPhone X" in n):
        return "iphone-x-xs"
    if any(k in n for k in ("8", "7", "6", "SE")):
        return "iphone-6-7-8"
    if "5" in n:
        return "iphone-5"
    return None


def phone_asset_id(product_type: Optional[str]) -> Optional[str]:
    """Папка iActivator-вектора для модели (точнее, чем phone_art_id): есть перёд и зад.

    Будущие модели (17/18), которых нет в наборе, сводим к ближайшему существующему.
    """
    if not product_type:
        return None
    n = model_name(product_type)
    pro = "Pro" in n
    # будущие линейки — ближайший доступный вектор
    if "18" in n or "17" in n:
        return "iphone_16_pro" if pro else "iphone_16"
    if "16" in n:
        if "16e" in n:
            return "iphone_8_se2_se3"      # 16e — компактный корпус в духе SE
        return "iphone_16_pro" if pro else "iphone_16"
    if "15" in n or "Air" in n:
        return "iphone_15_pro" if pro else "iphone_15"
    if "14" in n:
        return "iphone_14_pro" if pro else "iphone_13_14"
    if "13" in n:
        return "iphone_13_pro" if pro else "iphone_13_14"
    if "12" in n:
        return "iphone_12_pro" if pro else "iphone_12"
    if "11" in n:
        return "iphone_11_pro" if pro else "iphone_11"
    if "XR" in n:
        return "iphone_xr"
    if "XS" in n or "iPhone X" in n:
        return "iphone_x_xs"
    if "8" in n or "SE (2" in n or "SE (3" in n:
        return "iphone_8_se2_se3"
    if "7" in n:
        return "iphone_7_7plus"
    if "6" in n:
        return "iphone_6_6s"
    if "5" in n or "SE (1" in n or "SE (п" in n:
        return "iphone_5_5s_se1"
    return None
