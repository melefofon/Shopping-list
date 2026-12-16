"""
One-time helper to exchange a fresh Google EmbeddedSetup `oauth_token` cookie
for a long-lived `KEEP_MASTER_TOKEN` (used by gkeepapi).
"""
import secrets
import gpsoauth


def main():
    print("=== Google Keep Master Token Helper ===")
    print("1. Open an Incognito/Private window -> https://accounts.google.com/EmbeddedSetup")
    print("2. Sign in and click 'I agree' (a loading spinner at the end is normal).")
    print("3. Press F12 -> Application -> Cookies -> https://accounts.google.com")
    print("4. Copy the 'oauth_token' cookie value immediately (it expires in ~1-2 min).\n")

    email = input("Google Email: ").strip()
    oauth_token = input("Paste fresh oauth_token (starts with oauth2_4/...): ").strip()
    android_id = secrets.token_hex(8)  # fresh 16-char hex ID

    res = gpsoauth.exchange_token(email, oauth_token, android_id)
    if "Token" in res:
        print("\nSUCCESS! Add these two lines to your .env file (do NOT share the token):")
        print(f"KEEP_EMAIL={email}")
        print(f"KEEP_MASTER_TOKEN={res['Token']}")
    else:
        print("\nExchange failed:", res)
        print("Tips:")
        print(" - Make sure you used a brand-new Incognito window and clicked 'I agree'.")
        print(" - Paste the oauth_token within ~60 seconds of signing in (it is single-use).")
        print(" - If your account is Google Workspace (not @gmail.com) or has Advanced Protection,")
        print("   Google may block EmbeddedSetup; use the app's manual list mode instead.")


if __name__ == "__main__":
    main()
