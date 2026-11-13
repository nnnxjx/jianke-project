"""Read and compare product identity before Tmall image upload."""

import re
import unicodedata

IDENTITY_FIELDS = (('commonTitle', '药品通用名'), ('manufacturer', '生产企业'), ('approvalNumber', '批准文号'))


READ_IDENTITY_SCRIPT = r"""
const result = {commonTitle: [], manufacturer: [], approvalNumber: []};
const labels = {'药品通用名': 'commonTitle', '生产企业': 'manufacturer', '批准文号': 'approvalNumber'};
const seen = {commonTitle: new Set(), manufacturer: new Set(), approvalNumber: new Set()};
const cleanLabel = value => value.replace(/[\s*＊:：]/g, '').replace(/重要$/, '');
const visible = element => element.getClientRects().length > 0 &&
  getComputedStyle(element).visibility !== 'hidden';
// OTC publishes identity as text in a separate product-information card.
let productRoot = null;
for (const heading of document.querySelectorAll('h1,h2,h3,h4,div,span')) {
  if ((heading.textContent || '').trim() !== '产品信息' || !visible(heading)) continue;
  let container = heading.parentElement;
  for (let depth = 0; container && container !== document.body && depth < 8; depth++, container = container.parentElement) {
    if (container.querySelector('#base-card')) break;
    const text = container.textContent || '';
    if (/药品通用名\s*[:：]/.test(text) && /批准文号\s*[:：]/.test(text)) {
      productRoot = container;
      break;
    }
  }
  if (productRoot) break;
}
if (productRoot) {
  const pattern = /^\s*(药品通用名|生产企业|批准文号)\s*[:：]\s*([\s\S]+?)\s*$/;
  const matchText = text => {
    const match = text.match(pattern);
    return match && match[2].trim() ? match : null;
  };
  const nodes = [...productRoot.querySelectorAll('span,div,li,td,dd,p,label')].filter(visible);
  for (const node of nodes) {
    const text = node.textContent || '';
    const match = matchText(text);
    if (match && ![...node.querySelectorAll('span,div,li,td,dd,p,label')].some(child =>
      visible(child) && matchText(child.textContent || ''))) {
      // A value must not include neighboring attributes from an entire row.
      if (!/(?:药品通用名|批准文号|规格|品牌|药品名称|生产企业|产品剂型|药品类别)\s*[:：]/.test(match[2])) {
        result[labels[match[1]]].push(match[2].trim());
      }
    }
    const key = labels[cleanLabel(text)];
    const next = node.nextElementSibling;
    if (key && next && visible(next) && !next.querySelector('input,textarea') &&
        !/[：:]/.test(next.textContent || '') && (next.textContent || '').trim()) {
      result[key].push(next.textContent.trim());
    }
  }
  for (const key of Object.keys(result)) result[key] = [...new Set(result[key])];
  return result;
}
const root = document.getElementById('base-card');
if (!root) return result;
for (const label of root.querySelectorAll('label, span, div')) {
  const key = labels[cleanLabel(label.textContent || '')];
  if (!key || !visible(label)) continue;
  let container = label.parentElement;
  for (let depth = 0; container && container !== root && depth < 5; depth++, container = container.parentElement) {
    const inputs = [...container.querySelectorAll('input:not([type="hidden"]), textarea')].filter(visible);
    if (inputs.length > 1) break;
    if (inputs.length === 1) {
      if (!seen[key].has(inputs[0])) {
        seen[key].add(inputs[0]);
        result[key].push(inputs[0].value || '');
      }
      break;
    }
  }
}
return result;
"""


def clean(value):
    if not isinstance(value, str):
        return ''
    value = re.sub(r'\s+', '', unicodedata.normalize('NFKC', value)).casefold()
    return '' if value in ('nan', 'none', 'null', '-', '--', '暂无', '无', '未填写', '请选择') else value


def unique_value(values):
    if not isinstance(values, list) or not values or any(not clean(v) for v in values):
        return ''
    return values[0] if len({clean(v) for v in values}) == 1 else ''


def approval_numbers_match(expected, actual):
    def current_number(value):
        value = clean(value)
        if value.startswith('('):
            return ''
        match = re.fullmatch(r'(国药准字[a-z]+\d+)(?:\([^()]*\))*', value)
        return match.group(1) if match else value

    current = current_number(expected)
    other_current = current_number(actual)
    return bool(current and other_current) and current == other_current


def manufacturers_match(expected, actual):
    expected, actual = clean(expected), clean(actual)
    return bool(expected and actual) and (expected in actual or actual in expected)


def compare_identity(product, actual):
    """Return an explanatory error, or an empty string for a complete match."""
    differences = []
    for key, label in IDENTITY_FIELDS:
        expected = product.get(key)
        value = actual.get(key)
        if not clean(expected):
            differences.append(f'健客{label}缺失')
        elif not clean(value):
            differences.append(f'页面{label}缺失或存在歧义')
        else:
            if key == 'approvalNumber':
                matches = approval_numbers_match(expected, value)
            elif key == 'manufacturer':
                matches = manufacturers_match(expected, value)
            else:
                matches = clean(expected) == clean(value)
            if not matches:
                differences.append(f'{label}不一致（预期={expected}，页面={value}）')
    return '；'.join(differences)
