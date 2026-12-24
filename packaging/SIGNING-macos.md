# Подпись и нотаризация сборки для macOS

Без подписи macOS показывает «iFlasher повреждён» или «неустановленный
разработчик» (Gatekeeper). Чтобы этого не было, нужен **Apple Developer ID**
(программа Apple Developer, 99 $/год) и сертификат **Developer ID Application**.

CI (`.github/workflows/build.yml`, job `macos_arm`) подписывает и нотаризует
сборку **автоматически**, но только если в репозитории заданы секреты ниже.
Если их нет — сборка идёт как прежде (без подписи), ничего не ломается.

## Что нужно один раз сделать

1. Вступить в [Apple Developer Program](https://developer.apple.com/programs/).
2. В Keychain Access или на developer.apple.com создать сертификат
   **Developer ID Application** и экспортировать его в файл `.p12` с паролем.
3. Создать **app-specific password** для своего Apple ID:
   https://account.apple.com → «Вход и безопасность» → «Пароли приложений».
4. Узнать **Team ID**: https://developer.apple.com/account → Membership.

## Секреты репозитория

GitHub → Settings → Secrets and variables → Actions → **New repository secret**:

| Секрет | Что положить |
|---|---|
| `APPLE_CERT_P12` | содержимое `.p12` в base64: `base64 -i cert.p12 \| pbcopy` |
| `APPLE_CERT_PASSWORD` | пароль, которым защищён `.p12` |
| `APPLE_SIGN_IDENTITY` | имя сертификата целиком, напр. `Developer ID Application: Имя Фамилия (TEAMID)` |
| `APPLE_ID` | ваш Apple ID (почта) |
| `APPLE_TEAM_ID` | Team ID (10 символов) |
| `APPLE_APP_PASSWORD` | app-specific password из шага 3 |

Как только все шесть секретов заданы, следующая сборка выйдет подписанной и
нотаризованной — пользователи смогут открыть `.dmg` без предупреждений и без
интернета (билет нотаризации «пристаплен» к образу).

> Пока секретов нет, установку на Apple Silicon можно разово разрешить так:
> перетащить приложение в «Программы», затем в «Системные настройки →
> Конфиденциальность и безопасность» нажать «Всё равно открыть», либо в
> терминале `xattr -dr com.apple.quarantine /Applications/iFlasher.app`.
