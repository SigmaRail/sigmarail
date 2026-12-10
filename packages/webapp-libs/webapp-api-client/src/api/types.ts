import { AxiosRequestConfig } from 'axios';

export * from './auth/auth.types';
export * from './apolloError.types';

export type FieldError = {
  message?: string;
  code: string;
};

export type FieldErrors = FieldError[];

export type FormSubmitError<T = unknown> = { [key in keyof T | 'nonFieldErrors']?: FieldErrors };

export type PendingRequest = {
  request?: AxiosRequestConfig;
  /** The 401 this request failed with, so a failed refresh rejects it with its own error. */
  error?: unknown;
  resolve(value: any): void;
  reject(value: any): void;
};

export enum ApiClientEvents {
  FORCE_LOGOUT_REQUESTED = 'FORCE_LOGOUT_REQUESTED',
}
