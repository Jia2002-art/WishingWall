import type { User } from '../types'
import { apiRequest } from './http'

export interface AuthResponse {
  user: User
}

export const authApi = {
  me(): Promise<AuthResponse> {
    return apiRequest<AuthResponse>('GET', '/api/auth/me')
  },
  login(username: string, password: string, remember: boolean): Promise<AuthResponse> {
    return apiRequest<AuthResponse>('POST', '/api/auth/login', { username, password, remember })
  },
  register(username: string, password: string): Promise<AuthResponse> {
    return apiRequest<AuthResponse>('POST', '/api/auth/register', { username, password })
  },
  logout(): Promise<{ ok: boolean }> {
    return apiRequest<{ ok: boolean }>('POST', '/api/auth/logout')
  },
}
