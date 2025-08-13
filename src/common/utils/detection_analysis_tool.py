import requests
import json
import time
from selenium.webdriver.common.by import By

class JDDetectionAnalyzer:
    """京东检测分析工具"""
    
    def __init__(self, driver):
        self.driver = driver
    
    def analyze_detection_points(self):
        """分析可能的检测点"""
        results = {
            'browser_features': self.check_browser_features(),
            'javascript_environment': self.check_js_environment(),
            'timing_analysis': self.check_timing_patterns(),
            'network_analysis': self.check_network_patterns(),
            'behavioral_analysis': self.check_behavioral_patterns()
        }
        return results
    
    def check_browser_features(self):
        """检查浏览器特征"""
        features = {}
        
        # 检查navigator对象
        nav_script = """
        return {
            webdriver: typeof navigator.webdriver,
            plugins_length: navigator.plugins.length,
            languages: navigator.languages,
            platform: navigator.platform,
            userAgent: navigator.userAgent,
            vendor: navigator.vendor,
            cookieEnabled: navigator.cookieEnabled,
            onLine: navigator.onLine,
            hardwareConcurrency: navigator.hardwareConcurrency,
            maxTouchPoints: navigator.maxTouchPoints
        };
        """
        
        try:
            features['navigator'] = self.driver.execute_script(nav_script)
        except Exception as e:
            features['navigator_error'] = str(e)
        
        # 检查screen对象
        screen_script = """
        return {
            width: screen.width,
            height: screen.height,
            availWidth: screen.availWidth,
            availHeight: screen.availHeight,
            colorDepth: screen.colorDepth,
            pixelDepth: screen.pixelDepth
        };
        """
        
        try:
            features['screen'] = self.driver.execute_script(screen_script)
        except Exception as e:
            features['screen_error'] = str(e)
        
        # 检查window对象
        window_script = """
        return {
            innerWidth: window.innerWidth,
            innerHeight: window.innerHeight,
            outerWidth: window.outerWidth,
            outerHeight: window.outerHeight,
            devicePixelRatio: window.devicePixelRatio,
            chrome: typeof window.chrome,
            speechSynthesis: typeof window.speechSynthesis
        };
        """
        
        try:
            features['window'] = self.driver.execute_script(window_script)
        except Exception as e:
            features['window_error'] = str(e)
            
        return features
    
    def check_js_environment(self):
        """检查JavaScript环境"""
        js_checks = {}
        
        # 检查关键对象和方法
        checks_script = """
        return {
            // WebDriver检测
            webdriver_in_navigator: 'webdriver' in navigator,
            webdriver_value: navigator.webdriver,
            
            // Selenium特征检测
            selenium_vars: [
                typeof window._selenium,
                typeof window.__selenium_unwrapped,
                typeof window.__selenium_evaluate,
                typeof window.__webdriver_evaluate,
                typeof window.__driver_evaluate
            ],
            
            // PhantomJS检测
            phantomjs_vars: [
                typeof window.callPhantom,
                typeof window._phantom,
                typeof window.__phantom
            ],
            
            // Chrome特征检测
            chrome_object: typeof window.chrome,
            chrome_runtime: typeof (window.chrome && window.chrome.runtime),
            chrome_loadTimes: typeof (window.chrome && window.chrome.loadTimes),
            chrome_csi: typeof (window.chrome && window.chrome.csi),
            
            // 权限API
            permissions: typeof navigator.permissions,
            
            // WebGL检测
            webgl_support: (() => {
                try {
                    const canvas = document.createElement('canvas');
                    const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
                    if (gl) {
                        const vendor = gl.getParameter(gl.VENDOR);
                        const renderer = gl.getParameter(gl.RENDERER);
                        return {
                            vendor: vendor,
                            renderer: renderer,
                            version: gl.getParameter(gl.VERSION)
                        };
                    }
                    return null;
                } catch(e) {
                    return 'error: ' + e.message;
                }
            })(),
            
            // Canvas指纹
            canvas_fingerprint: (() => {
                try {
                    const canvas = document.createElement('canvas');
                    const ctx = canvas.getContext('2d');
                    ctx.textBaseline = 'top';
                    ctx.font = '14px Arial';
                    ctx.fillText('Browser fingerprint test 🔒', 2, 2);
                    return canvas.toDataURL();
                } catch(e) {
                    return 'error: ' + e.message;
                }
            })(),
            
            // 插件检测
            plugins_info: (() => {
                const plugins = [];
                for (let i = 0; i < navigator.plugins.length; i++) {
                    plugins.push({
                        name: navigator.plugins[i].name,
                        filename: navigator.plugins[i].filename,
                        description: navigator.plugins[i].description
                    });
                }
                return plugins;
            })(),
            
            // 字体检测
            fonts_available: (() => {
                const testFonts = ['Arial', 'Verdana', 'Times New Roman', 'Courier New', 'serif', 'monospace'];
                const available = [];
                const canvas = document.createElement('canvas');
                const context = canvas.getContext('2d');
                
                testFonts.forEach(font => {
                    context.font = '72px ' + font;
                    const metrics = context.measureText('test');
                    available.push({
                        font: font,
                        width: metrics.width
                    });
                });
                return available;
            })()
        };
        """
        
        try:
            js_checks = self.driver.execute_script(checks_script)
        except Exception as e:
            js_checks['error'] = str(e)
            
        return js_checks
    
    def check_timing_patterns(self):
        """检查时序模式"""
        timing_data = {}
        
        # 页面加载时间
        timing_script = """
        if (window.performance && window.performance.timing) {
            const t = window.performance.timing;
            return {
                navigationStart: t.navigationStart,
                loadEventEnd: t.loadEventEnd,
                domContentLoadedEventEnd: t.domContentLoadedEventEnd,
                responseEnd: t.responseEnd,
                domComplete: t.domComplete,
                totalLoadTime: t.loadEventEnd - t.navigationStart,
                domReadyTime: t.domContentLoadedEventEnd - t.navigationStart
            };
        }
        return null;
        """
        
        try:
            timing_data['performance'] = self.driver.execute_script(timing_script)
        except Exception as e:
            timing_data['performance_error'] = str(e)
        
        # 检查资源加载时间
        resources_script = """
        if (window.performance && window.performance.getEntriesByType) {
            const resources = window.performance.getEntriesByType('resource');
            return resources.slice(0, 10).map(r => ({
                name: r.name,
                duration: r.duration,
                transferSize: r.transferSize,
                type: r.initiatorType
            }));
        }
        return null;
        """
        
        try:
            timing_data['resources'] = self.driver.execute_script(resources_script)
        except Exception as e:
            timing_data['resources_error'] = str(e)
            
        return timing_data
    
    def check_network_patterns(self):
        """检查网络模式"""
        network_data = {}
        
        # 获取当前请求的Headers
        headers_script = """
        // 尝试获取请求headers（可能不完全准确）
        return {
            userAgent: navigator.userAgent,
            language: navigator.language,
            languages: navigator.languages,
            cookieEnabled: navigator.cookieEnabled,
            doNotTrack: navigator.doNotTrack,
            referrer: document.referrer,
            location: {
                href: location.href,
                protocol: location.protocol,
                host: location.host
            }
        };
        """
        
        try:
            network_data['client_info'] = self.driver.execute_script(headers_script)
        except Exception as e:
            network_data['client_info_error'] = str(e)
        
        # 检查连接信息
        connection_script = """
        return {
            connection: navigator.connection ? {
                effectiveType: navigator.connection.effectiveType,
                downlink: navigator.connection.downlink,
                rtt: navigator.connection.rtt
            } : null,
            onLine: navigator.onLine
        };
        """
        
        try:
            network_data['connection'] = self.driver.execute_script(connection_script)
        except Exception as e:
            network_data['connection_error'] = str(e)
            
        return network_data
    
    def check_behavioral_patterns(self):
        """检查行为模式"""
        behavior_data = {}
        
        # 检查事件监听器
        events_script = """
        return {
            mouseEvents: [
                'click', 'mousedown', 'mouseup', 'mousemove', 'mouseover'
            ].map(event => ({
                event: event,
                hasListener: document.body ? 
                    document.body.addEventListener !== undefined : false
            })),
            
            focusEvents: {
                hasFocus: document.hasFocus(),
                activeElement: document.activeElement ? document.activeElement.tagName : null,
                hidden: document.hidden,
                visibilityState: document.visibilityState
            },
            
            scrollInfo: {
                scrollX: window.scrollX || window.pageXOffset || 0,
                scrollY: window.scrollY || window.pageYOffset || 0,
                scrollHeight: document.documentElement.scrollHeight,
                clientHeight: document.documentElement.clientHeight
            }
        };
        """
        
        try:
            behavior_data['events'] = self.driver.execute_script(events_script)
        except Exception as e:
            behavior_data['events_error'] = str(e)
            
        return behavior_data
    
    def detect_jd_specific_checks(self):
        """检测京东特定的反爬检查"""
        jd_checks = {}
        
        # 检查页面是否包含拦截信息
        try:
            page_source = self.driver.page_source
            jd_checks['blocked'] = "未经京东授权的软件操作" in page_source
            jd_checks['normal_page'] = "page-product-lauch-new" in page_source
            jd_checks['current_url'] = self.driver.current_url
            jd_checks['title'] = self.driver.title
        except Exception as e:
            jd_checks['page_check_error'] = str(e)
        
        # 检查特定的京东JS检测
        jd_js_script = """
        return {
            // 检查可能的京东检测函数
            jdDetection: (() => {
                const suspiciousFunctions = [
                    'checkAutomation',
                    'detectWebDriver', 
                    'antiBot',
                    'verifyHuman',
                    'securityCheck'
                ];
                
                const found = [];
                suspiciousFunctions.forEach(func => {
                    if (typeof window[func] !== 'undefined') {
                        found.push(func);
                    }
                });
                return found;
            })(),
            
            // 检查可能的检测变量
            suspiciousVars: (() => {
                const vars = ['__jdBot', '__automation', '__webdriver_script_fn'];
                const found = [];
                vars.forEach(v => {
                    if (typeof window[v] !== 'undefined') {
                        found.push(v);
                    }
                });
                return found;
            })(),
            
            // 检查iframe
            iframes: document.getElementsByTagName('iframe').length,
            
            // 检查可能的验证码或拦截元素
            captchaElements: (() => {
                const selectors = [
                    '.captcha', '#captcha', '[id*="captcha"]',
                    '.verify', '#verify', '[id*="verify"]',
                    '.block', '#block', '[class*="block"]'
                ];
                
                const found = [];
                selectors.forEach(sel => {
                    try {
                        const elements = document.querySelectorAll(sel);
                        if (elements.length > 0) {
                            found.push({
                                selector: sel,
                                count: elements.length
                            });
                        }
                    } catch(e) {}
                });
                return found;
            })()
        };
        """
        
        try:
            jd_checks['js_detection'] = self.driver.execute_script(jd_js_script)
        except Exception as e:
            jd_checks['js_detection_error'] = str(e)
            
        return jd_checks
    
    def generate_report(self):
        """生成完整的检测分析报告"""
        print("🔍 开始分析京东反爬检测...")
        
        all_results = self.analyze_detection_points()
        jd_specific = self.detect_jd_specific_checks()
        
        report = {
            'timestamp': time.time(),
            'analysis_results': all_results,
            'jd_specific_checks': jd_specific,
            'summary': self._generate_summary(all_results, jd_specific)
        }
        
        return report
    
    def _generate_summary(self, analysis_results, jd_checks):
        """生成分析摘要"""
        summary = {
            'detection_risk': 'LOW',
            'issues_found': [],
            'recommendations': []
        }
        
        # 检查webdriver属性
        nav_info = analysis_results.get('browser_features', {}).get('navigator', {})
        if nav_info.get('webdriver') != 'undefined':
            summary['issues_found'].append('webdriver属性未正确隐藏')
            summary['detection_risk'] = 'HIGH'
            summary['recommendations'].append('修复navigator.webdriver属性')
        
        # 检查插件数量
        if nav_info.get('plugins_length', 0) < 2:
            summary['issues_found'].append('插件数量异常')
            summary['detection_risk'] = 'MEDIUM'
            summary['recommendations'].append('增加真实的浏览器插件')
        
        # 检查Chrome对象
        window_info = analysis_results.get('browser_features', {}).get('window', {})
        if window_info.get('chrome') == 'undefined':
            summary['issues_found'].append('Chrome对象缺失')
            summary['detection_risk'] = 'HIGH'
            summary['recommendations'].append('添加完整的Chrome对象')
        
        # 检查是否被京东拦截
        if jd_checks.get('blocked', False):
            summary['issues_found'].append('已被京东检测并拦截')
            summary['detection_risk'] = 'CRITICAL'
            summary['recommendations'].append('需要更全面的反检测措施')
        
        if jd_checks.get('normal_page', False):
            summary['issues_found'].append('页面正常加载')
            if summary['detection_risk'] == 'LOW':
                summary['detection_risk'] = 'SUCCESS'
        
        return summary
    
    def print_report(self, report):
        """打印分析报告"""
        print("\n" + "="*60)
        print("📊 京东反爬检测分析报告")
        print("="*60)
        
        summary = report['summary']
        
        # 打印检测风险等级
        risk_colors = {
            'SUCCESS': '✅',
            'LOW': '🟢', 
            'MEDIUM': '🟡',
            'HIGH': '🟠',
            'CRITICAL': '🔴'
        }
        
        risk = summary['detection_risk']
        print(f"\n🎯 检测风险等级: {risk_colors.get(risk, '❓')} {risk}")
        
        # 打印发现的问题
        if summary['issues_found']:
            print(f"\n⚠️  发现的问题:")
            for i, issue in enumerate(summary['issues_found'], 1):
                print(f"   {i}. {issue}")
        
        # 打印建议
        if summary['recommendations']:
            print(f"\n💡 改进建议:")
            for i, rec in enumerate(summary['recommendations'], 1):
                print(f"   {i}. {rec}")
        
        # 打印关键检测点
        print(f"\n🔍 关键检测点分析:")
        
        # Navigator信息
        nav_info = report['analysis_results'].get('browser_features', {}).get('navigator', {})
        if nav_info:
            print(f"   • WebDriver属性: {nav_info.get('webdriver', 'N/A')}")
            print(f"   • 插件数量: {nav_info.get('plugins_length', 'N/A')}")
            print(f"   • 用户代理: {nav_info.get('userAgent', 'N/A')[:50]}...")
        
        # 页面状态
        jd_info = report['jd_specific_checks']
        if jd_info:
            print(f"   • 页面被拦截: {'是' if jd_info.get('blocked') else '否'}")
            print(f"   • 正常页面加载: {'是' if jd_info.get('normal_page') else '否'}")
            print(f"   • 当前URL: {jd_info.get('current_url', 'N/A')}")
        
        print("\n" + "="*60)

# 使用示例
def run_detection_analysis(driver):
    """运行检测分析"""
    analyzer = JDDetectionAnalyzer(driver)
    report = analyzer.generate_report()
    analyzer.print_report(report)
    return report