# Security Migration Cleanup Checklist

Temporary backwards-compatibility shims added on branch `security/auth-rate-limiting` (H1, M4, M6) so existing clients can upgrade without breaking or forcing a PIN reset. Once all your clients are updated and have checked in / verified their PIN at least once, you can remove the items below.

---

## 1. Android Legacy SHA-256 Parent PIN Fallback (M6)
**Safe to remove when:** All Android child devices have updated to the PBKDF2 build and verified their parent PIN at least once (which auto-upgrades the stored hash).

- [ ] `apps/child-android/app/src/main/java/com/sproutshield/child/data/local/SecureStorage.kt`
  - In `ParentPinHasher.verify`: remove the legacy static-salt SHA-256 fallback branch (`// Legacy static-salt SHA-256 format ...`) and simplify `verify(pin, stored)` to return `Boolean` instead of `Pair<Boolean, Boolean>`.
  - In `SecureStorage.verifyParentPin`: remove the `if (matched && needsUpgrade) { setParentPin(pin) }` auto-upgrade block and return `ParentPinHasher.verify(pin, stored)` directly.
- [ ] `apps/child-android/app/src/test/java/com/sproutshield/child/data/local/ParentPinHasherTest.kt`
  - Remove `legacy sha256 pin verifies and signals transparent upgrade` and update the remaining assertions if `verify` returns `Boolean`.

---

## 2. Windows Legacy SHA-256 Parent PIN Fallback (M6)
**Safe to remove when:** All Windows child PCs have updated to the PBKDF2 build and verified their parent PIN at least once.

- [ ] `apps/child-windows/src/SproutShield.ChildWindows.Tray/TraySettingsStore.cs`
  - In `VerifyParentPin(string pin)`: remove the `// Legacy static-salt SHA-256 format ...` `try/catch` block at the bottom of the method, and return `false` when `!stored.StartsWith(Pbkdf2Prefix, StringComparison.Ordinal)`.

---

## 3. Web Dashboard Legacy `localStorage` Token Cleanup (H1)
**Safe to remove when:** All parent browsers have loaded the cookie-based web dashboard and logged in once.

- [ ] `apps/web/app/login/page.tsx` — remove `localStorage.removeItem("sproutshield_token");`
- [ ] `apps/web/app/register/page.tsx` — remove `localStorage.removeItem("sproutshield_token");`
- [ ] `apps/web/components/AuthGuard.tsx` — remove `localStorage.removeItem("sproutshield_token");` inside `.catch(...)`
- [ ] `apps/web/app/dashboard/layout.tsx` — remove `localStorage.removeItem("sproutshield_token");` inside `logout()`

---

## 4. Optional: Parent `Authorization: Bearer` Fallback on Server (H1)
**Note:** Unlike items 1–3, the server E2E test suite (`services/server/tests/e2e/*.py`) and any API scripts/curl calls currently use `Authorization: Bearer <token>` from `POST /api/v1/auth/login`. Only remove this if you want strictly cookie-only parent auth and are ready to update the test suite.

- [ ] `services/server/app/api/deps.py`
  - In `get_current_user`: read only `request.cookies.get(settings.auth_cookie_name)` instead of `credentials.credentials if credentials else ...`.
- [ ] `services/server/app/api/v1/auth.py`
  - In `logout_parent`: read only `request.cookies.get(settings.auth_cookie_name)` (remove the `Authorization: Bearer` header parsing).
  - Optionally stop returning `access_token` in `login_parent` / `change_password` response bodies.
