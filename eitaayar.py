import requests
import json
import logging
import os

logger = logging.getLogger(__name__)

class EitaayarClient:
    """
    سرویس ارسال پیام و رسانه به ایتا از طریق API ایتایار (eitaayar.ir)
    """
    BASE_URL = "https://eitaayar.ir/api"

    def __init__(self, token: str, channel_id: str):
        self.token = token
        self.channel_id = channel_id

    def send_message(self, text: str) -> dict:
        """
        ارسال پیام متنی ساده به کانال ایتا
        """
        url = f"{self.BASE_URL}/{self.token}/sendMessage"
        payload = {
            "chat_id": self.channel_id,
            "text": text,
            "date": 0
        }
        try:
            response = requests.post(url, data=payload, timeout=15)
            logger.info(f"Eitaayar send_message status: {response.status_code}, resp: {response.text}")
            return response.json() if response.ok else {"status": False, "error": response.text}
        except Exception as e:
            logger.error(f"Error sending message to Eitaayar: {e}")
            return {"status": False, "error": str(e)}

    def send_file(self, file_path: str, caption: str = "") -> dict:
        """
        ارسال عکس یا فایل همراه با کپشن به کانال ایتا
        """
        url = f"{self.BASE_URL}/{self.token}/sendFile"
        payload = {
            "chat_id": self.channel_id,
            "caption": caption,
            "date": 0
        }
        
        try:
            with open(file_path, "rb") as f:
                files = {"file": f}
                response = requests.post(url, data=payload, files=files, timeout=30)
                logger.info(f"Eitaayar send_file status: {response.status_code}, resp: {response.text}")
                return response.json() if response.ok else {"status": False, "error": response.text}
        except Exception as e:
            logger.error(f"Error sending file to Eitaayar: {e}")
            return {"status": False, "error": str(e)}
