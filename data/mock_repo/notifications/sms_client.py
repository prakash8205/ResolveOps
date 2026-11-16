def send_sms(provider, to: str, text: str) -> None:
    # Always GSM-7; non-Latin characters are replaced with '?'
    provider.send(to=to, body=text, encoding="GSM-7")
