/**
 * Types and interfaces for VectorTrading mobile client.
 */

import type { CliError, Envelope, CliEvent, StreamHandle, Transport } from './transport';

export type { CliError, Envelope, CliEvent, StreamHandle, Transport };

export interface ConnectionInfo {
  host: string;
  port: number;
  token: string;
  deviceId: string;
  serverName: string;
  scope?: string;
}

export interface ServerInfo {
  name: string;
  version: string;
  home_label?: string;
}

export interface PairRequest {
  code: string;
  device_name: string;
  platform: 'ios' | 'android';
}

export interface PairResponse {
  device_id: string;
  token: string;
  scope: string;
  server: ServerInfo;
}

export interface MeResponse {
  device_id: string;
  name: string;
  scope: string;
  created: string;
  server: ServerInfo;
}

export type EncryptionType = 'loopback' | 'vpn' | 'lan' | 'unencrypted';

export interface EncryptionBadgeInfo {
  type: EncryptionType;
  label: string;
  encrypted: boolean;
  description: string;
}

export type ConnectionStatus = 'connected' | 'reconnecting' | 'offline' | 'unauthorized';
