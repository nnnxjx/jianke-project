import requests


def getProduct(productId):
    try:
        response = requests.get(
            "https://acgi.jianke.com/details/api/app/mainData/" + str(productId),
            timeout=30,
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None
