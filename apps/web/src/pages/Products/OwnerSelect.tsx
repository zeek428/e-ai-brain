import { Select } from 'antd';
import type { SelectProps } from 'antd';
import { useMemo } from 'react';

import type { ProductOwnerCandidateRecord } from '../../data/management';

type OwnerSelectProps = SelectProps<string> & {
  candidates: ProductOwnerCandidateRecord[];
  candidatesLoading: boolean;
};

export function OwnerSelect({ candidates, candidatesLoading, ...selectProps }: OwnerSelectProps) {
  const baseOptions = useMemo(
    () =>
      candidates.map((candidate) => ({
        label: `${candidate.displayName}（${candidate.username}）`,
        value: candidate.displayName,
      })),
    [candidates],
  );
  const currentValue = typeof selectProps.value === 'string' ? selectProps.value.trim() : '';
  const options =
    currentValue && !baseOptions.some((option) => option.value === currentValue)
      ? [{ label: currentValue, value: currentValue }, ...baseOptions]
      : baseOptions;
  return (
    <Select
      allowClear
      loading={candidatesLoading}
      optionFilterProp="label"
      placeholder="请选择负责人"
      showSearch
      {...selectProps}
      options={options}
    />
  );
}
