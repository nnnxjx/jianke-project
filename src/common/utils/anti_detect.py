import os
import sys
import random
import time
import json
import base64
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.common.action_chains import ActionChains
import undetected_chromedriver as uc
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


class EnhancedAntiDetectDriver:
    """
    增强版反检测WebDriver类
    针对京东等高级反爬网站的检测绕过
    """
    
    def __init__(self, browser_type='chrome', user_data_dir=None):
        self.browser_type = browser_type
        self.user_data_dir = user_data_dir
        self.driver = None
        self.device_fingerprint = self._generate_device_fingerprint()
    
    def _generate_device_fingerprint(self):
        """生成设备指纹"""
        return {
            'screen_width': random.choice([1920, 1366, 1440, 1536]),
            'screen_height': random.choice([1080, 768, 900, 864]),
            'color_depth': 24,
            'pixel_ratio': 1,
            'timezone_offset': -480,  # 北京时间
            'language': 'zh-CN',
            'platform': 'Win32',
            'webgl_vendor': 'Google Inc. (Intel)',
            'webgl_renderer': 'ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0, D3D11)'
        }
    
    def create_driver(self, headless=False, maximize=True):
        """创建增强反检测WebDriver"""
        if self.browser_type.lower() == 'chrome':
            return self._create_enhanced_chrome_driver(headless, maximize)
        else:
            raise ValueError(f"不支持的浏览器类型: {self.browser_type}")
    
    def _create_enhanced_chrome_driver(self, headless, maximize):
        """创建增强版Chrome WebDriver"""
        
        # 获取Chrome路径
        chrome_path = self._get_chrome_path()
        
        # 设置用户数据目录
        if not self.user_data_dir:
            local_appdata = os.environ.get('LOCALAPPDATA')
            self.user_data_dir = os.path.join(local_appdata, 'Google', 'Chrome', f'UserDataRPA_{int(time.time())}')
        
        # 创建Chrome选项
        options = webdriver.ChromeOptions()
        options.binary_location = chrome_path
        
        # 基础配置
        self._add_basic_stealth_options(options, headless)
        
        # 高级反检测配置
        self._add_advanced_stealth_options(options)
        
        # 京东特定配置
        self._add_jd_specific_options(options)
        
        # 实验性选项
        self._add_experimental_options(options)
        
        # 创建Service
        service = Service(executable_path="./resources/chromedriver139.exe")
        
        # 创建WebDriver
        driver = webdriver.Chrome(options=options, service=service)
        
        # 执行高级反检测脚本
        self._execute_enhanced_stealth_scripts(driver)
        
        # 设置窗口
        if maximize:
            driver.maximize_window()
        else:
            driver.set_window_size(self.device_fingerprint['screen_width'], 
                                 self.device_fingerprint['screen_height'])
        
        # 模拟真实用户行为
        self._simulate_human_behavior(driver)
        
        self.driver = driver
        return driver
    
    def _get_chrome_path(self):
        """获取Chrome路径"""
        possible_paths = [
            os.path.join(os.environ.get('PROGRAMFILES', ''), 'Google', 'Chrome', 'Application', 'chrome.exe'),
            os.path.join(os.environ.get('PROGRAMFILES(X86)', ''), 'Google', 'Chrome', 'Application', 'chrome.exe'),
            os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Google', 'Chrome', 'Application', 'chrome.exe')
        ]
        
        for path in possible_paths:
            if os.path.exists(path):
                return path
        
        raise FileNotFoundError("未找到Chrome浏览器，请确保已安装Chrome")
    
    def _add_basic_stealth_options(self, options, headless):
        """添加基础隐身选项"""
        if headless:
            options.add_argument("--headless=new")
            # 在headless模式下设置虚拟显示器
            options.add_argument("--virtual-time-budget=5000")
        
        # 用户数据目录
        options.add_argument(f"--user-data-dir={self.user_data_dir}")
        
        # 核心反检测选项
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
        options.add_experimental_option('useAutomationExtension', False)
        
        # 系统配置
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--disable-extensions")
        options.add_argument("--disable-plugins")
        # options.add_argument("--disable-images")  # 禁用图片加载以提高速度
        
        # 安全和隐私
        options.add_argument("--disable-web-security")
        options.add_argument("--allow-running-insecure-content")
        options.add_argument("--ignore-certificate-errors")
        options.add_argument("--ignore-ssl-errors")
        options.add_argument("--ignore-certificate-errors-spki-list")
        
        # 禁用各种检测
        options.add_argument("--disable-features=VizDisplayCompositor")
        options.add_argument("--disable-features=TranslateUI")
        options.add_argument("--disable-ipc-flooding-protection")
        options.add_argument("--disable-backgrounding-occluded-windows")
        options.add_argument("--disable-renderer-backgrounding")
        options.add_argument("--disable-field-trial-config")
        options.add_argument("--disable-back-forward-cache")
        options.add_argument("--disable-hang-monitor")
        options.add_argument("--disable-prompt-on-repost")
        options.add_argument("--disable-client-side-phishing-detection")
        options.add_argument("--disable-component-extensions-with-background-pages")
        
        # 禁用日志和监控
        options.add_argument("--disable-logging")
        options.add_argument("--disable-log-file")
        options.add_argument("--log-level=3")
        options.add_argument("--silent")
    
    def _add_advanced_stealth_options(self, options):
        """添加高级隐身选项"""
        # 随机User-Agent（使用真实的Chrome版本）
        # user_agents = [
        #     "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
        #     "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36",
        #     "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
        # ]
        # options.add_argument(f"--user-agent={random.choice(user_agents)}")
        
        # 随机窗口位置
        x_pos = random.randint(0, 100)
        y_pos = random.randint(0, 100)
        options.add_argument(f"--window-position={x_pos},{y_pos}")
        
        # 内存和性能优化
        options.add_argument("--memory-pressure-off")
        options.add_argument("--max_old_space_size=4096")
        
        # 禁用特定功能
        options.add_argument("--disable-dev-tools")
        options.add_argument("--disable-software-rasterizer")
        options.add_argument("--disable-background-timer-throttling")
    
    def _add_jd_specific_options(self, options):
        """添加京东特定的反检测选项"""
        # 京东可能检测的特定特征
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-features=VizDisplayCompositor,AudioServiceOutOfProcess")
        
        # 模拟真实浏览器的命令行参数
        options.add_argument("--flag-switches-begin")
        options.add_argument("--flag-switches-end")
        options.add_argument("--origin-trial-disabled-features=SecurePaymentConfirmation")
    
    def _add_experimental_options(self, options):
        """添加实验性选项"""
        prefs = {
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
            "profile.default_content_setting_values.notifications": 2,
            "profile.default_content_setting_values.popups": 2,
            "profile.default_content_setting_values.geolocation": 2,
            "profile.default_content_setting_values.media_stream": 2,
            # "profile.managed_default_content_settings.images": 2,
            "webrtc.ip_handling_policy": "disable_non_proxied_udp",
            "webrtc.multiple_routes_enabled": False,
            "webrtc.nonproxied_udp_enabled": False
        }
        options.add_experimental_option("prefs", prefs)
        
        # Chrome DevTools Protocol
        options.add_experimental_option("detach", True)
    
    def _execute_enhanced_stealth_scripts(self, driver):
        """执行增强版隐身脚本"""
        # 基础stealth脚本
        stealth_js = self._get_comprehensive_stealth_js()
        
        # 通过CDP注入脚本
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": stealth_js
        })
        
        # 禁用webdriver检测
        driver.execute_cdp_cmd("Runtime.evaluate", {
            "expression": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        })
        
        # 设置视口
        # driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
        #     'width': self.device_fingerprint['screen_width'],
        #     'height': self.device_fingerprint['screen_height'],
        #     'deviceScaleFactor': self.device_fingerprint['pixel_ratio'],
        #     'mobile': False
        # })
    
    def _get_comprehensive_stealth_js(self):
        """获取综合隐身JavaScript代码"""
        return f"""
        // 1. 完全移除webdriver属性
        Object.defineProperty(navigator, 'webdriver', {{
            get: () => undefined,
            configurable: true,
            enumerable: false
        }});
        
        // 2. 修复navigator.plugins
        Object.defineProperty(navigator, 'plugins', {{
            get: () => [
                {{
                    0: {{ type: "application/x-google-chrome-pdf", suffixes: "pdf", description: "Portable Document Format" }},
                    description: "Portable Document Format",
                    filename: "internal-pdf-viewer",
                    length: 1,
                    name: "Chrome PDF Plugin"
                }},
                {{
                    0: {{ type: "application/pdf", suffixes: "pdf", description: "" }},
                    description: "",
                    filename: "mhjfbmdgcfjbbpaeojofohoefgiehjai",
                    length: 1,
                    name: "Chrome PDF Viewer"
                }},
                {{
                    0: {{ type: "application/x-nacl", suffixes: "", description: "Native Client Executable" }},
                    description: "Native Client Executable",
                    filename: "internal-nacl-plugin",
                    length: 1,
                    name: "Native Client"
                }}
            ]
        }});
        
        // 3. 修复navigator.languages
        Object.defineProperty(navigator, 'languages', {{
            get: () => ['zh-CN', 'zh', 'en-US', 'en'],
            configurable: true
        }});
        
        // 4. 修复chrome对象
        if (!window.chrome) {{
            window.chrome = {{}};
        }}
        
        if (!window.chrome.runtime) {{
            window.chrome.runtime = {{}};
        }}
        
        if (!window.chrome.runtime.onConnect) {{
            window.chrome.runtime.onConnect = undefined;
        }}
        
        if (!window.chrome.runtime.onMessage) {{
            window.chrome.runtime.onMessage = undefined;
        }}
        
        window.chrome.loadTimes = function() {{
            return {{
                commitLoadTime: performance.now() / 1000,
                connectionInfo: 'h2',
                finishDocumentLoadTime: performance.now() / 1000 + Math.random(),
                finishLoadTime: performance.now() / 1000 + Math.random(),
                firstPaintAfterLoadTime: 0,
                firstPaintTime: performance.now() / 1000 + Math.random(),
                navigationType: 'Other',
                npnNegotiatedProtocol: 'h2',
                requestTime: performance.now() / 1000,
                startLoadTime: performance.now() / 1000,
                wasAlternateProtocolAvailable: false,
                wasFetchedViaSpdy: true,
                wasNpnNegotiated: true
            }};
        }};
        
        window.chrome.csi = function() {{
            return {{
                onloadT: Date.now(),
                pageT: Math.random() * 1000,
                startE: Date.now() - Math.random() * 1000,
                tran: 15
            }};
        }};
        
        // 5. 修复权限API
        const originalQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = (parameters) => (
            parameters.name === 'notifications' ?
                Promise.resolve({{ state: Notification.permission }}) :
                originalQuery(parameters)
        );
        
        // 6. 模拟真实的屏幕属性
        Object.defineProperty(screen, 'colorDepth', {{
            get: () => {self.device_fingerprint['color_depth']},
            configurable: true
        }});
        
        Object.defineProperty(screen, 'pixelDepth', {{
            get: () => {self.device_fingerprint['color_depth']},
            configurable: true
        }});
        
        Object.defineProperty(window, 'devicePixelRatio', {{
            get: () => {self.device_fingerprint['pixel_ratio']},
            configurable: true
        }});
        
        // 7. 修复WebGL
        const getParameter = WebGLRenderingContext.getParameter;
        WebGLRenderingContext.prototype.getParameter = function(parameter) {{
            if (parameter === 37445) {{
                return '{self.device_fingerprint['webgl_vendor']}';
            }}
            if (parameter === 37446) {{
                return '{self.device_fingerprint['webgl_renderer']}';
            }}
            return getParameter(parameter);
        }};
        
        // 8. 修复canvas指纹
        const toBlob = HTMLCanvasElement.prototype.toBlob;
        const toDataURL = HTMLCanvasElement.prototype.toDataURL;
        const getImageData = CanvasRenderingContext2D.prototype.getImageData;
        
        const noisify = function(canvas, context) {{
            const shift = {{
                'r': Math.floor(Math.random() * 10) - 5,
                'g': Math.floor(Math.random() * 10) - 5,
                'b': Math.floor(Math.random() * 10) - 5,
                'a': Math.floor(Math.random() * 10) - 5
            }};
            
            const width = canvas.width;
            const height = canvas.height;
            if (width && height) {{
                const imageData = getImageData.apply(context, [0, 0, width, height]);
                for (let i = 0; i < height; i++) {{
                    for (let j = 0; j < width; j++) {{
                        const n = ((i * (width * 4)) + (j * 4));
                        imageData.data[n + 0] = imageData.data[n + 0] + shift.r;
                        imageData.data[n + 1] = imageData.data[n + 1] + shift.g;
                        imageData.data[n + 2] = imageData.data[n + 2] + shift.b;
                        imageData.data[n + 3] = imageData.data[n + 3] + shift.a;
                    }}
                }}
                context.putImageData(imageData, 0, 0);
            }}
        }};
        
        // 9. 添加真实的错误处理
        window.addEventListener('error', function(e) {{
            // 静默处理错误，模拟真实浏览器行为
        }});
        
        // 10. 模拟用户交互
        let mouseX = {self.device_fingerprint['screen_width']} / 2;
        let mouseY = {self.device_fingerprint['screen_height']} / 2;
        
        document.addEventListener('DOMContentLoaded', function() {{
            setTimeout(() => {{
                // 模拟鼠标移动
                mouseX += Math.random() * 20 - 10;
                mouseY += Math.random() * 20 - 10;
                
                const event = new MouseEvent('mousemove', {{
                    clientX: mouseX,
                    clientY: mouseY,
                    bubbles: true
                }});
                document.dispatchEvent(event);
            }}, Math.random() * 2000 + 1000);
        }});
        
        // 11. 修复timing API
        if (window.performance && window.performance.timing) {{
            const timing = window.performance.timing;
            const navigationStart = timing.navigationStart;
            const randomOffset = Math.random() * 100;
            
            Object.defineProperty(timing, 'loadEventEnd', {{
                get: () => navigationStart + randomOffset + 2000,
                configurable: true
            }});
            
            Object.defineProperty(timing, 'domContentLoadedEventEnd', {{
                get: () => navigationStart + randomOffset + 1000,
                configurable: true
            }});
        }}
        
        // 12. 防止检测自动化工具
        const originalEval = window.eval;
        window.eval = function(code) {{
            if (typeof code === 'string' && (
                code.includes('webdriver') ||
                code.includes('__driver_evaluate') ||
                code.includes('__webdriver_evaluate') ||
                code.includes('selenium') ||
                code.includes('chromedriver')
            )) {{
                return undefined;
            }}
            return originalEval.call(this, code);
        }};
        
        console.log('Enhanced stealth mode activated');
        """
    
    def _simulate_human_behavior(self, driver):
        """模拟真实的人类行为"""
        # 随机等待
        time.sleep(random.uniform(1, 3))
        
        # 模拟鼠标移动
        try:
            actions = ActionChains(driver)
            actions.move_by_offset(random.randint(1, 100), random.randint(1, 100))
            actions.perform()
        except:
            pass
    
    def visit_jd_backend(self, url="https://ware-jdm.jd.com/productLauchNew/productLauchNew?source=1"):
        """访问京东后台的专用方法"""
        if not self.driver:
            raise RuntimeError("请先创建WebDriver实例")
        
        print("正在访问京东后台...")
        
        # 首先访问京东主页建立session
        self.driver.get("https://www.jd.com")
        time.sleep(random.uniform(2, 4))
        
        # 模拟一些页面交互
        try:
            # 随机滚动
            self.driver.execute_script("window.scrollTo(0, Math.random() * 500);")
            time.sleep(random.uniform(1, 2))
            
            # 模拟鼠标悬停
            actions = ActionChains(self.driver)
            actions.move_by_offset(random.randint(100, 300), random.randint(100, 300))
            actions.perform()
            time.sleep(random.uniform(0.5, 1.5))
            
        except Exception as e:
            print(f"模拟交互时出错: {e}")
        
        # 然后访问目标页面
        print("正在访问目标页面...")
        self.driver.get(url)
        
        # 等待页面加载
        try:
            WebDriverWait(self.driver, 30).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        except Exception as e:
            print(f"等待页面加载时出错: {e}")
        
        return self.driver
    
    def get_request_headers(self):
        """获取当前请求的headers信息用于分析"""
        if not self.driver:
            return None
            
        headers_script = """
        return Object.fromEntries(
            Object.entries(performance.getEntriesByType('navigation')[0] || {}).
            filter(([key]) => key.includes('request') || key.includes('header'))
        );
        """
        
        try:
            return self.driver.execute_script(headers_script)
        except:
            return None
    
    def close(self):
        """关闭浏览器"""
        if self.driver:
            self.driver.quit()
            self.driver = None
    
    def __enter__(self):
        """上下文管理器入口"""
        return self.create_driver()
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器出口"""
        self.close()

# 使用示例和测试代码
if __name__ == "__main__":
    # 创建增强版反检测驱动
    # detector = EnhancedAntiDetectDriver()
    driver = uc.Chrome()
    driver.get("https://ware-jdm.jd.com/productLauchNew/productLauchNew?source=1")
    time.sleep(100000)

    # try:
    #     # 创建驱动器
    #     driver = detector.create_driver(headless=False, maximize=True)
        
    #     # 访问京东后台
    #     detector.visit_jd_backend()
        
    #     print("页面加载完成，正在检测是否被拦截...")
        
    #     # 检查是否出现拦截信息
    #     try:
    #         # 等待一段时间让页面完全加载
    #         time.sleep(5)
            
    #         # 检查页面内容
    #         page_source = driver.page_source
    #         if "未经京东授权的软件操作" in page_source:
    #             print("❌ 仍然被检测为自动化操作")
    #         elif "page-product-lauch-new" in page_source:
    #             print("✅ 成功绕过检测，页面正常加载")
    #         else:
    #             print("⚠️  页面状态未知，需要进一步检查")
                
    #         # 获取当前URL和标题
    #         print(f"当前URL: {driver.current_url}")
    #         print(f"页面标题: {driver.title}")
    #         analyzer = JDDetectionAnalyzer(driver)
    #         report = analyzer.generate_report()
    #         analyzer.print_report(report)
    #     except Exception as e:
    #         print(f"检测页面状态时出错: {e}")
        
        # 保持浏览器开启以便观察
    #     input("按回车键退出...")
        
    # except Exception as e:
    #     print(f"运行出错: {e}")
    # finally:
    #     detector.close()