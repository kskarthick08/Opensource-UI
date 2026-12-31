const { randomBytes } = require('node:crypto')
const { writeFileSync } = require('node:fs')
const { resolve } = require('node:path')

const envPath = resolve(__dirname, '..', '.env')
const secret = (bytes = 32) => randomBytes(bytes).toString('hex')
const databasePassword = secret()
const content = [
  '# Local development only. Never use these credentials in production.',
  'POSTGRES_DB=workspace',
  'POSTGRES_USER=workspace',
  `POSTGRES_PASSWORD=${databasePassword}`,
  `DATABASE_URL=postgresql://workspace:${databasePassword}@postgres:5432/workspace`,
  `JWT_SECRET=${secret()}`,
  `MFA_ENCRYPTION_KEY=${randomBytes(32).toString('base64url')}=`,
  'DEV_USER_EMAIL=user@example.com',
  `DEV_USER_PASSWORD=${secret(18)}`,
  'DEV_ADMIN_EMAIL=admin@example.com',
  `DEV_ADMIN_PASSWORD=${secret(18)}`,
  '',
].join('\n')

try {
  writeFileSync(envPath, content, { flag: 'wx', mode: 0o600 })
  console.log(`Created local credentials in ${envPath}. Keep this file private.`)
} catch (error) {
  if (error.code === 'EEXIST') {
    console.log(`Using existing ${envPath}; no credentials were changed.`)
  } else {
    throw error
  }
}
