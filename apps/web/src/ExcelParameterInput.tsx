import { useEffect, useRef, useState } from 'react';
import { Button, Input, Radio, Space, Typography } from 'antd';
import { UploadOutlined } from '@ant-design/icons';

export type UploadedInputFile = { id: string; reference: string; fileName: string };

export function ExcelParameterInput({ id, value, onChange, title, uploadByDefault, upload, release, busy }: {
  id?: string; value?: string; onChange?: (value?: string) => void; title: string; uploadByDefault: boolean;
  upload: (file: File) => Promise<UploadedInputFile | undefined>; release: (reference?: string) => void; busy: boolean;
}) {
  const [mode, setMode] = useState(uploadByDefault ? 'upload' : 'path');
  const [fileName, setFileName] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);
  useEffect(() => { if (!value?.startsWith('rpa-file://')) setFileName(''); }, [value]);
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Radio.Group value={mode} disabled={busy} onChange={(event) => {
      release(value); onChange?.(undefined); setFileName(''); setMode(event.target.value);
    }} options={[{ value: 'upload', label: '上传 Excel' }, { value: 'path', label: 'Agent 本地路径' }]} />
    {mode === 'path' ? <Input id={id} value={value} onChange={(event) => onChange?.(event.target.value)} placeholder="执行 Agent 机器上的文件路径" />
      : <><Button icon={<UploadOutlined />} disabled={busy} onClick={() => fileInput.current?.click()}>选择 Excel 文件</Button><input ref={fileInput} id={id} type="file" accept=".xlsx,.xls" aria-label={`${title}：选择 Excel`} disabled={busy}
        style={{ display: 'none' }}
        onChange={async (event) => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (!file) return;
          const uploaded = await upload(file);
          if (uploaded) { release(value); onChange?.(uploaded.reference); setFileName(uploaded.fileName); }
        }} />{busy && <Typography.Text>正在上传 Excel…</Typography.Text>}{fileName && <Typography.Text>{fileName}</Typography.Text>}</>}
  </Space>;
}
