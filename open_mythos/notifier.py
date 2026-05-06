import requests

class TelegramNotifier:
    def __init__(self, bot_token, chat_id):
        self.token = bot_token
        self.chat_id = chat_id
        self.base = f"https://api.telegram.org/bot{bot_token}"

    def send(self, message):
        try:
            requests.post(f"{self.base}/sendMessage", data={
                'chat_id': self.chat_id,
                'text': message,
                'parse_mode': 'HTML'
            }, timeout=10)
        except Exception as e:
            print(f"Telegram error: {e}")
