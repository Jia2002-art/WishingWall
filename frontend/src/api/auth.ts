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
  register(username: string, password: string, nickname?: string): Promise<AuthResponse> {
    const body: Record<string, unknown> = { username, password }
    if (nickname) body.nickname = nickname
    return apiRequest<AuthResponse>('POST', '/api/auth/register', body)
  },
  logout(): Promise<{ ok: boolean }> {
    return apiRequest<{ ok: boolean }>('POST', '/api/auth/logout')
  },
  updateProfile(nickname: string): Promise<AuthResponse> {
    return apiRequest<AuthResponse>('PATCH', '/api/auth/profile', { nickname })
  },
  uploadAvatar(file: File): Promise<AuthResponse> {
    const form = new FormData()
    form.append('file', file)
    return apiRequest<AuthResponse>('POST', '/api/auth/avatar', form)
  },
  resetAvatar(): Promise<AuthResponse> {
    return apiRequest<AuthResponse>('DELETE', '/api/auth/avatar')
  },
}
