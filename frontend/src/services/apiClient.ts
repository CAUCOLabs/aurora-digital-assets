export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api'

function authorizationHeaders(): Record<string, string> {
  const token = sessionStorage.getItem('aurora_access_token')
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function postJson<TResponse, TPayload>(
  path: string,
  payload: TPayload,
): Promise<TResponse> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...authorizationHeaders(),
    },
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    throw new Error(
      `Backend request failed with status ${response.status} ${response.statusText}`,
    )
  }

  return response.json() as Promise<TResponse>
}

export async function getJson<TResponse>(path: string): Promise<TResponse> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: authorizationHeaders(),
  })

  if (!response.ok) {
    throw new Error(
      `Backend request failed with status ${response.status} ${response.statusText}`,
    )
  }

  return response.json() as Promise<TResponse>
}
