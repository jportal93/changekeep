#!/usr/bin/env bash
# Opens wrapped keys with key services running locally: LocalStack (the AWS KMS API), OpenBao (the Vault API, also over TLS
# with a certificate authority made here) and Lowkey Vault (the Azure Key Vault API). Needs docker and openssl.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
image="${1:-quay.io/debezium/server:$(grep '^appVersion:' "$here/../../charts/changekeep/Chart.yaml" | tr -d '" ' | cut -d: -f2)}"
network=changekeep-kms-test
tls="$(mktemp -d)"
cleanup() { docker rm -f ck-kms-aws ck-kms-vault ck-kms-azure >/dev/null 2>&1 || true; docker network rm "$network" >/dev/null 2>&1 || true; rm -rf "$tls"; }
trap cleanup EXIT
docker rm -f ck-kms-aws ck-kms-vault ck-kms-azure >/dev/null 2>&1 || true
docker network rm "$network" >/dev/null 2>&1 || true
authority() { openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=changekeep test $1" -keyout "$tls/$1.key" -out "$tls/$1.crt" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign" >/dev/null 2>&1; }
authority ca
authority other-ca
openssl req -newkey rsa:2048 -nodes -subj "/CN=ck-kms-vault" -keyout "$tls/tls.key" -out "$tls/tls.csr" >/dev/null 2>&1
printf 'subjectAltName=DNS:ck-kms-vault\nextendedKeyUsage=serverAuth\n' > "$tls/ext"
openssl x509 -req -in "$tls/tls.csr" -CA "$tls/ca.crt" -CAkey "$tls/ca.key" -CAcreateserial -days 2 -extfile "$tls/ext" -out "$tls/tls.crt" >/dev/null 2>&1
printf 'listener "tcp" {\n  address = "0.0.0.0:8300"\n  tls_cert_file = "/tls/tls.crt"\n  tls_key_file = "/tls/tls.key"\n}\n' > "$tls/listener.hcl"
chmod 755 "$tls"; chmod 644 "$tls"/*
docker network create "$network" >/dev/null
docker run -d --name ck-kms-aws --network "$network" -e SERVICES=kms,sts localstack/localstack:3.8.1 >/dev/null
docker run -d --name ck-kms-vault --network "$network" --cap-add IPC_LOCK -v "$tls:/tls:ro" quay.io/openbao/openbao:2.1.0 \
  server -dev -dev-root-token-id=root -dev-listen-address=0.0.0.0:8200 -config=/tls/listener.hcl >/dev/null
docker run -d --name ck-kms-azure --network "$network" nagyesta/lowkey-vault:4.0.0-ubi9-minimal >/dev/null
for _ in $(seq 1 60); do docker exec ck-kms-aws awslocal kms list-keys >/dev/null 2>&1 && break; sleep 2; done
for _ in $(seq 1 30); do docker exec -e BAO_ADDR=http://127.0.0.1:8200 ck-kms-vault bao status >/dev/null 2>&1 && break; sleep 1; done

key_id=$(docker exec ck-kms-aws awslocal kms create-key --query KeyMetadata.KeyId --output text)
read -r aws_plain aws_wrapped <<<"$(docker exec ck-kms-aws awslocal kms generate-data-key --key-id "$key_id" --key-spec AES_256 --query '[Plaintext,CiphertextBlob]' --output text)"

bao() { docker exec -e BAO_ADDR=http://127.0.0.1:8200 -e BAO_TOKEN=root ck-kms-vault bao "$@"; }
bao secrets enable transit >/dev/null
bao write -f transit/keys/changekeep >/dev/null
vault_wrapped=$(bao write -field=ciphertext transit/datakey/wrapped/changekeep bits=256)
vault_plain=$(bao write -field=plaintext transit/decrypt/changekeep ciphertext="$vault_wrapped")
bao write -f transit/keys/changekeep/rotate >/dev/null

docker run --rm --entrypoint bash --network "$network" -e AWS_ACCESS_KEY_ID=test -e AWS_SECRET_ACCESS_KEY=test -e CK_VAULT_TOKEN=root \
  -v "$here/../../charts/changekeep/files:/transform-source:ro" -v "$here/live:/tests:ro" -v "$tls:/tls:ro" "$image" -c '
    set -euo pipefail
    cd /debezium
    libs=$(printf "%s:" lib/*.jar)
    java -m jdk.compiler/com.sun.tools.javac.Main -nowarn -cp "$libs" -d /tmp/classes /transform-source/*.java /tests/KmsLive.java
    run() { java -cp "$libs/tmp/classes" KmsLive "$@" 2>&1 | grep -v -e LogManager -e JBossLoggerFinder; }
    run "AWS KMS, access key" "$0" "$1" kms.provider=aws kms.aws.region=us-east-1 kms.aws.endpoint=http://ck-kms-aws:4566
    echo not-a-real-token > /tmp/web-identity
    AWS_ROLE_ARN=arn:aws:iam::000000000000:role/changekeep AWS_WEB_IDENTITY_TOKEN_FILE=/tmp/web-identity \
      run "AWS KMS, role of the service account" "$0" "$1" kms.provider=aws kms.aws.region=us-east-1 kms.aws.endpoint=http://ck-kms-aws:4566 kms.aws.stsEndpoint=http://ck-kms-aws:4566
    run "Vault API, token, after rotating the service key" "$2" "$3" kms.provider=vault kms.vault.address=http://ck-kms-vault:8200 kms.vault.key=changekeep kms.vault.auth=token
    if java -cp "$libs/tmp/classes" KmsLive "wrong key" "$2" "$1" kms.provider=vault kms.vault.address=http://ck-kms-vault:8200 kms.vault.key=changekeep kms.vault.auth=token >/tmp/out 2>&1; then
      echo "a key wrapped by another service was accepted"; exit 1
    fi
    grep -o "Vault refused the request: HTTP [0-9]*" /tmp/out | head -1
    secure="kms.provider=vault kms.vault.address=https://ck-kms-vault:8300 kms.vault.key=changekeep kms.vault.auth=token"
    run "Vault API over TLS, with its certificate authority" "$2" "$3" $secure kms.vault.caFile=/tls/ca.crt
    for case in "without the certificate authority|" "with another certificate authority|kms.vault.caFile=/tls/other-ca.crt"; do
      if java -cp "$libs/tmp/classes" KmsLive "tls" "$2" "$3" $secure ${case#*|} >/tmp/out 2>&1; then
        echo "Vault over TLS was trusted ${case%%|*}"; exit 1
      fi
      echo "Vault API over TLS, ${case%%|*}: refused ($(grep -o "the certificate of the service is not trusted.*" /tmp/out | head -1))"
    done
  ' "$aws_plain" "$aws_wrapped" "$vault_plain" "$vault_wrapped"

docker run --rm --entrypoint bash --network container:ck-kms-azure \
  -v "$here/../../charts/changekeep/files:/transform-source:ro" -v "$here/live:/tests:ro" "$image" -c '
    set -euo pipefail
    cd /debezium
    vault=https://localhost:8443
    api() { curl -sk -m 20 -X POST "$vault/keys/$1?api-version=7.4" -H "Content-Type: application/json" -H "Authorization: Bearer emulator-token" -d "$2"; }
    field() { grep -o "\"$1\":\"[^\"]*\"" | head -n 1 | cut -d\" -f4; }
    for _ in $(seq 1 60); do curl -sk -m 3 "$vault/ping" >/dev/null 2>&1 && break; sleep 2; done
    version=$(api pii/create "{\"kty\":\"RSA\",\"key_size\":2048,\"key_ops\":[\"encrypt\",\"decrypt\",\"wrapKey\",\"unwrapKey\"]}" | field kid | sed "s|.*/||")
    plain=$(head -c 32 /dev/urandom | base64 -w 0)
    answer=$(api "pii/$version/encrypt" "{\"alg\":\"RSA-OAEP-256\",\"value\":\"$(printf %s "$plain" | tr "+/" "-_" | tr -d "=")\"}")
    kid=$(printf %s "$answer" | field kid)
    wrapped=$(printf %s "$answer" | field value)
    api pii/create "{\"kty\":\"RSA\",\"key_size\":2048,\"key_ops\":[\"encrypt\",\"decrypt\",\"wrapKey\",\"unwrapKey\"]}" >/dev/null
    echo | java -m java.base/sun.security.tools.keytool.Main -printcert -rfc -sslserver localhost:8443 2>/dev/null > /tmp/emulator.pem
    java -m java.base/sun.security.tools.keytool.Main -importcert -noprompt -alias emulator -file /tmp/emulator.pem -keystore /tmp/trust.p12 -storepass changeit >/dev/null 2>&1
    libs=$(printf "%s:" lib/*.jar)
    java -m jdk.compiler/com.sun.tools.javac.Main -nowarn -cp "$libs" -d /tmp/classes /transform-source/*.java /tests/AzureLive.java
    java -Djavax.net.ssl.trustStore=/tmp/trust.p12 -Djavax.net.ssl.trustStorePassword=changeit -cp "$libs/tmp/classes" AzureLive \
      "Azure Key Vault API, after a new key version (1: wrapped key with its key id. 2: without it)" \
      "$vault" pii "$plain" "$kid|$wrapped" "$wrapped" 2>&1 | grep -v -e LogManager -e JBossLoggerFinder
  '
