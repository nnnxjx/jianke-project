OLD_MEDICAL_SELECT_POPPER_XPATH = (
    '//div[contains(@class,"rcd-popper") and @aria-hidden="false"]'
)
NEW_MEDICAL_SELECT_POPPER_XPATH = (
    '//div[contains(@class,"jd-popper") and @aria-hidden="false"]'
)
MEDICAL_SELECT_POPPER_XPATH = (
    f"({OLD_MEDICAL_SELECT_POPPER_XPATH} | {NEW_MEDICAL_SELECT_POPPER_XPATH})"
)

MEDICAL_SELECT_LIST_XPATH = (
    '//ul[contains(@class,"rcd-select-dropdown__list") '
    'or contains(@class,"jd-select-dropdown__list")]'
)

OLD_MERCHANT_SKU_POPOVER_XPATH = (
    '//div[contains(@class,"rcd-popper") and '
    '(not(@aria-hidden) or @aria-hidden="false")]'
)
NEW_MERCHANT_SKU_POPOVER_XPATH = (
    '//div[contains(@class,"jd-popper") and '
    'contains(@class,"header-config-custom") and @aria-hidden="false"]'
)
MERCHANT_SKU_POPOVER_XPATH = (
    f"({OLD_MERCHANT_SKU_POPOVER_XPATH} | {NEW_MERCHANT_SKU_POPOVER_XPATH})"
)

OLD_MEDICAL_SALES_ATTRIBUTE_INPUT_XPATH = (
    '//div[@title="健康销售属性"]'
    '//div[contains(@class,"rcd-row")]//input'
)
NEW_MEDICAL_SALES_ATTRIBUTE_INPUT_XPATH = (
    '//div[@title="健康销售属性"]'
    '//input[contains(@class,"jd-input__inner") or '
    'contains(@class,"rcd-input__inner")][@readonly]'
)

OLD_STANDARD_PRODUCT_DRAWER_XPATH = (
    '//div[contains(@class,"rcd-overlay") and '
    'not(contains(@style,"display: none"))]'
    '//div[@aria-label="选择标品" and @aria-modal="true"]'
)
NEW_STANDARD_PRODUCT_DRAWER_XPATH = (
    '//div[contains(@class,"jd-drawer") and '
    'contains(@class,"attr-list-drawer") and '
    '@aria-label="选择标品" and @aria-modal="true" and '
    'not(ancestor::*[contains(@style,"display: none")])]'
)
STANDARD_PRODUCT_DRAWER_XPATH = (
    f"({OLD_STANDARD_PRODUCT_DRAWER_XPATH} | "
    f"{NEW_STANDARD_PRODUCT_DRAWER_XPATH})"
)


def xpath_literal(value) -> str:
    value = str(value)
    if '"' not in value:
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    parts = value.split('"')
    return "concat(" + ", '\"', ".join(f'"{part}"' for part in parts) + ")"


def medical_select_option_xpath(value, *, exact=True) -> str:
    value_literal = xpath_literal(value)
    text_condition = (
        f"normalize-space(.)={value_literal}"
        if exact
        else f"contains(normalize-space(.),{value_literal})"
    )
    return (
        f"{MEDICAL_SELECT_POPPER_XPATH}{MEDICAL_SELECT_LIST_XPATH}"
        f"//li[{text_condition}]"
    )


def medical_select_empty_xpath() -> str:
    return (
        f"{MEDICAL_SELECT_POPPER_XPATH}//*"
        '[contains(concat(" ",normalize-space(@class)," ")," vc-select-empty ") '
        'or contains(concat(" ",normalize-space(@class)," "),'
        '" rcd-select-dropdown__empty ") '
        'or contains(concat(" ",normalize-space(@class)," "),'
        '" jd-select-dropdown__empty ")]'
    )


def medical_select_highlighted_option_xpath(value) -> str:
    value_literal = xpath_literal(value)
    return (
        f"{MEDICAL_SELECT_POPPER_XPATH}{MEDICAL_SELECT_LIST_XPATH}"
        f'//li//font[contains(normalize-space(.),{value_literal}) '
        'and contains(translate(@style," ",""),"color:#3768FA")]/ancestor::li'
    )


def product_property_content_xpath(field_name) -> str:
    field_literal = xpath_literal(field_name)
    old_xpath = (
        '//div[@title="商品属性"]'
        f'//span[@title={field_literal}]/parent::*/parent::*/'
        'div[contains(concat(" ",normalize-space(@class)," "),'
        '" rcd-form-item__content ")]'
    )
    new_xpath = (
        '//div[@title="商品属性"]'
        '//div[contains(concat(" ",normalize-space(@class)," "),'
        '" shop-dynamic-component ")]['
        'div[contains(concat(" ",normalize-space(@class)," "),'
        '" shop-dynamic-component-title ")]/span['
        f'normalize-space()={field_literal}]]/'
        'div[contains(concat(" ",normalize-space(@class)," "),'
        '" shop-form-item-tips ")]'
    )
    return f"({old_xpath} | {new_xpath})"


def product_property_dropdown_trigger_xpath(field_name) -> str:
    return (
        f"{product_property_content_xpath(field_name)}"
        '//*[contains(concat(" ",normalize-space(@class)," ")," adv-select ")]'
    )


def product_property_dropdown_value_xpath(field_name) -> str:
    return (
        f"{product_property_content_xpath(field_name)}"
        '//*[contains(concat(" ",normalize-space(@class)," "),'
        '" is-has-model-value ")]'
    )


def product_property_dropdown_option_xpath(value) -> str:
    return (
        '//div[@aria-hidden="false"]//*['
        'contains(concat(" ",normalize-space(@class)," "),'
        '" rcd-select-dropdown ") or '
        'contains(concat(" ",normalize-space(@class)," "),'
        '" jd-select-dropdown ")]'
        f'//li[normalize-space(.)={xpath_literal(value)}]'
    )


def merchant_sku_column_item_xpath() -> str:
    return (
        f"{MERCHANT_SKU_POPOVER_XPATH}"
        '//div[contains(concat(" ",normalize-space(@class)," "),'
        '" column-item ") and contains(normalize-space(.),"商家SKU")]'
    )


def merchant_sku_checkbox_input_xpath() -> str:
    return (
        f"{merchant_sku_column_item_xpath()}"
        '//span[contains(@class,"rcd-checkbox__input") or '
        'contains(@class,"jd-checkbox__input")]'
    )


def merchant_sku_checked_marker_xpath() -> str:
    return (
        f"{merchant_sku_checkbox_input_xpath()}"
        '[contains(concat(" ",normalize-space(@class)," ")," is-checked ")]'
    )


def medical_sales_attribute_input_xpath(index: int) -> str:
    return (
        f"({OLD_MEDICAL_SALES_ATTRIBUTE_INPUT_XPATH} | "
        f"{NEW_MEDICAL_SALES_ATTRIBUTE_INPUT_XPATH})[{index + 1}]"
    )


def standard_product_drawer_xpath() -> str:
    return STANDARD_PRODUCT_DRAWER_XPATH


def standard_product_setting_input_xpath() -> str:
    return (
        f"{standard_product_setting_dialog_xpath()}"
        '//table[contains(@class,"rcd-table__body") or '
        'contains(@class,"jd-table__body")]'
        '//input[contains(@class,"rcd-input__inner") or '
        'contains(@class,"jd-input__inner")]'
    )


def standard_product_setting_dialog_xpath() -> str:
    return (
        '//div[@aria-label="标品设置" and '
        'not(ancestor::*[contains(@style,"display: none")])]'
    )
