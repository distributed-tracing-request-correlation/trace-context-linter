// No @opentelemetry/instrumentation import anywhere in this file.
const axios = require('axios');

async function fetchUser(id) {
  const response = await fetch(`https://users.internal/${id}`);
  return response.json();
}

async function fetchConfig() {
  return axios.get('https://config.internal/app');
}

module.exports = { fetchUser, fetchConfig };
