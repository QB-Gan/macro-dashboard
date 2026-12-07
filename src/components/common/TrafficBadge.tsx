import React from 'react';
import { ToneColor, TrafficLight } from '../../types/dashboard';
import {
  getLightDotClasses,
  getLightLabel,
  getToneBadgeClasses,
} from '../../utils/format';

interface TrafficBadgeProps {
  light: TrafficLight;
  label?: string;
  size?: 'sm' | 'md';
  pulse?: boolean;
}

export const TrafficBadge: React.FC<TrafficBadgeProps> = ({
  light,
  label,
  size = 'sm',
  pulse = false,
}) => {
  const text = label ?? getLightLabel(light);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium ${getToneBadgeClasses(
        light
      )} ${size === 'sm' ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs'}`}
    >
      <span
        className={`rounded-full ${getLightDotClasses(light)} ${
          size === 'sm' ? 'h-1.5 w-1.5' : 'h-2 w-2'
        } ${pulse ? 'animate-pulse' : ''}`}
      />
      <span>{text}</span>
    </span>
  );
};

interface ToneTagProps {
  label: string;
  tone: ToneColor;
}

export const ToneTag: React.FC<ToneTagProps> = ({ label, tone }) => {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium ${getToneBadgeClasses(
        tone
      )}`}
    >
      {label}
    </span>
  );
};
