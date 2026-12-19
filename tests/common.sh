# Общие функции тестовых сценариев (подключается командой source из tests/labN.sh)
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY   # localhost — без прокси/VPN
export NO_PROXY="*"
GW=https://localhost:8443
SHOW="python3 tests/show.py"

title() { echo; echo "=================================================================="; echo "$1"; echo "=================================================================="; }

# Получить JWT пользователя: token <логин> <пароль>
token() {
  curl -sk -X POST $GW/auth/token -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"password\":\"$2\"}" \
    | python3 -c 'import sys,json; print(json.load(sys.stdin).get("access_token", ""))'
}

# Вызов метода шлюза с выводом HTTP-кода: call <путь> [параметры curl ...]
call() { local path=$1; shift; curl -sk -w '\nHTTP-код: %{http_code}\n' -G "$GW$path" "$@"; }

# Дождаться, пока шлюз начнёт отвечать
for i in $(seq 60); do curl -sk -o /dev/null "$GW/docs" && break; sleep 2; done
TOKEN=$(token student 'Lab-Student!')
AUTH="Authorization: Bearer $TOKEN"

# Для отрицательных проверок сравниваем код с ожидаемым и завершаем сценарий при расхождении.
expect_http() {
  local expected=$1 response
  shift
  response=$(call "$@") || return 1
  printf '%s\n' "$response"
  [[ "$response" == *"HTTP-код: $expected" ]]
}
