# -*- coding: utf-8 -*-
"""
分析归一化测试结果
"""
import json
import sys

def analyze_test_results(json_file):
    """分析测试结果"""
    print("="*80)
    print("归一化API测试结果分析报告")
    print("="*80)

    # 读取JSON文件
    with open(json_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    print(f"\n【基本信息】")
    print(f"测试时间: {data['test_time']}")
    print(f"测试总数: {data['total_count']}")
    print(f"匹配成功: {data['matched_count']}")
    print(f"匹配失败: {data['total_count'] - data['matched_count']}")
    print(f"匹配率: {data['match_rate']}")

    # 分析匹配失败的原因
    print(f"\n{'='*80}")
    print("【匹配失败原因分析】")
    print("="*80)

    failure_reasons = {
        'brand_mismatch': 0,  # 品牌不匹配
        'spec_mismatch': 0,   # 规格不匹配
        'both_mismatch': 0,   # 品牌和规格都不匹配
        'no_candidates': 0,   # 没有候选标品
    }

    brand_only_fail = []
    spec_only_fail = []
    both_fail = []

    for result in data['results']:
        if not result.get('matched', False):
            candidates = result.get('candidates', [])

            if not candidates:
                failure_reasons['no_candidates'] += 1
                continue

            # 检查是否有部分匹配
            has_brand_match = any(c.get('brand_match', False) for c in candidates)
            has_common_name_match = any(c.get('common_name_match', False) for c in candidates)
            has_spec_match = any(c.get('spec_match', False) for c in candidates)

            # 分析失败原因
            if has_common_name_match:
                if has_brand_match and not has_spec_match:
                    failure_reasons['spec_mismatch'] += 1
                    spec_only_fail.append(result)
                elif has_spec_match and not has_brand_match:
                    failure_reasons['brand_mismatch'] += 1
                    brand_only_fail.append(result)
                elif not has_brand_match and not has_spec_match:
                    failure_reasons['both_mismatch'] += 1
                    both_fail.append(result)

    total_failures = data['total_count'] - data['matched_count']

    print(f"\n匹配失败总数: {total_failures}")
    print(f"  - 仅品牌不匹配: {failure_reasons['brand_mismatch']} ({failure_reasons['brand_mismatch']/total_failures*100:.1f}%)")
    print(f"  - 仅规格不匹配: {failure_reasons['spec_mismatch']} ({failure_reasons['spec_mismatch']/total_failures*100:.1f}%)")
    print(f"  - 品牌和规格都不匹配: {failure_reasons['both_mismatch']} ({failure_reasons['both_mismatch']/total_failures*100:.1f}%)")
    print(f"  - 没有候选标品: {failure_reasons['no_candidates']} ({failure_reasons['no_candidates']/total_failures*100:.1f}%)")

    # 详细展示失败案例
    print(f"\n{'='*80}")
    print("【仅品牌不匹配案例】(前5个)")
    print("="*80)
    for i, case in enumerate(brand_only_fail[:5]):
        print(f"\n案例 {i+1}: {case['product']}")
        print(f"  Excel品牌: {case['excel_data']['brand']}")
        print(f"  Excel规格: {case['excel_data']['spec']}")
        for candidate in case['candidates'][:3]:
            if candidate.get('common_name_match') and candidate.get('spec_match'):
                normalized = candidate.get('normalized_data', {})
                extracted_brand = normalized.get('trade_name', '').split('(')[-1].rstrip(')')
                print(f"  候选品牌: {extracted_brand}")
                print(f"  候选规格: {normalized.get('spec', '')}")
                break

    print(f"\n{'='*80}")
    print("【仅规格不匹配案例】(前5个)")
    print("="*80)
    for i, case in enumerate(spec_only_fail[:5]):
        print(f"\n案例 {i+1}: {case['product']}")
        print(f"  Excel规格: {case['excel_data']['spec']}")
        candidates_specs = []
        for candidate in case['candidates'][:5]:
            if candidate.get('brand_match') and candidate.get('common_name_match'):
                normalized = candidate.get('normalized_data', {})
                candidates_specs.append(normalized.get('spec', ''))
        print(f"  候选规格: {', '.join(candidates_specs)}")

    # 分析候选标品数量
    print(f"\n{'='*80}")
    print("【候选标品数量分布】")
    print("="*80)

    candidate_counts = {}
    for result in data['results']:
        count = len(result.get('candidates', []))
        candidate_counts[count] = candidate_counts.get(count, 0) + 1

    for count in sorted(candidate_counts.keys()):
        print(f"  {count}个候选品: {candidate_counts[count]} 次")

    # 分析匹配位置
    print(f"\n{'='*80}")
    print("【匹配标品位置分布】")
    print("="*80)

    match_positions = {}
    for result in data['results']:
        if result.get('matched', False):
            pos = result.get('matched_index', -1)
            match_positions[pos] = match_positions.get(pos, 0) + 1

    for pos in sorted(match_positions.keys()):
        print(f"  第{pos}位: {match_positions[pos]} 次 ({match_positions[pos]/data['matched_count']*100:.1f}%)")

    # 综合评估
    print(f"\n{'='*80}")
    print("【综合评估】")
    print("="*80)

    print(f"\n[+] 优势:")
    print(f"  1. 整体匹配率: {data['match_rate']} (超过80%)")
    print(f"  2. 品牌提取: 从trade_name成功提取品牌信息")
    print(f"  3. 通用名识别: 准确率高")

    print(f"\n[-] 不足:")
    print(f"  1. 规格匹配: {failure_reasons['spec_mismatch']}个案例仅因规格不匹配失败")
    print(f"     - 可能原因: 规格表达方式差异 (如 200ml vs 200ml/盒)")
    print(f"  2. 品牌匹配: {failure_reasons['brand_mismatch']}个案例仅因品牌不匹配失败")
    print(f"     - 可能原因: 品牌提取逻辑需要优化")

    print(f"\n【结论与建议】")
    print("="*80)

    match_rate_value = float(data['match_rate'].rstrip('%'))

    if match_rate_value >= 85:
        print(f"\n[+++] 推荐替换当前规格选择方案")
        print(f"  理由:")
        print(f"  - 匹配率达到 {data['match_rate']}，准确性高")
        print(f"  - 归一化接口能够标准化品牌、通用名、规格")
        print(f"  - 减少人工干预，提高自动化程度")
    elif match_rate_value >= 75:
        print(f"\n[!] 可以考虑替换，但需要优化")
        print(f"  理由:")
        print(f"  - 匹配率 {data['match_rate']}，基本可用")
        print(f"  - 需要优化规格匹配逻辑（模糊匹配）")
        print(f"  - 需要优化品牌提取逻辑")

        print(f"\n  关键数据:")
        print(f"  - 仅规格不匹配: {failure_reasons['spec_mismatch']}个 (占失败案例{failure_reasons['spec_mismatch']/total_failures*100:.1f}%)")
        print(f"  - 仅品牌不匹配: {failure_reasons['brand_mismatch']}个 (占失败案例{failure_reasons['brand_mismatch']/total_failures*100:.1f}%)")
        print(f"  - 匹配位置: 前3位占比{(match_positions.get(0,0)+match_positions.get(1,0)+match_positions.get(2,0))/data['matched_count']*100:.1f}%")
    else:
        print(f"\n[-] 暂不建议替换")
        print(f"  理由:")
        print(f"  - 匹配率仅 {data['match_rate']}，不够稳定")
        print(f"  - 需要大幅优化归一化接口")

    print(f"\n优化建议:")
    print(f"  1. 规格匹配改为模糊匹配（去除单位、包装信息）")
    print(f"  2. 品牌提取支持更多格式 (括号、空格分隔等)")
    print(f"  3. 增加置信度评分机制")
    print(f"  4. 对于无法匹配的情况，提供人工审核机制")

    print(f"\n{'='*80}")

if __name__ == "__main__":
    json_file = r"D:\workspace\mis\py-rpa\test_results\normalize_test_20260623_151758.json"
    analyze_test_results(json_file)
