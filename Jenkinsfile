library 'jianke-library@master'

def map = [
    kNamespace       : 'mall-dev',
    kConfigs         : 'kubernetes/*.yaml',
    kSkip            : false,
    kSshServer       : '172.17.240.123',
    kSshCredentialsId: 'local-cluster',
    robotKey         : '4ee0436c-48b9-4d5e-9870-02540637b662',
    podName          : 'rpa-platform-builder',
    images           : [
        [id: 'api', image: 'rpa-platform-api', context: 'apps/api', dockerfile: 'apps/api/Dockerfile'],
        [id: 'web', image: 'rpa-platform-web', context: 'apps/web', dockerfile: 'apps/web/Dockerfile']
    ]
]

multiImageCD map
