import { useId } from "react";

interface Props {
  accept: string;
  disabled?: boolean;
  onSelect: (file: File) => void;
  label?: string;
}

export function ImageUpload({ accept, disabled, onSelect, label = "Choose image" }: Props) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-700">
        {label}
      </label>
      <input
        id={id}
        type="file"
        accept={accept}
        disabled={disabled}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onSelect(file);
          e.target.value = ""; // allow re-selecting the same file
        }}
        className="block w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border-0 file:bg-slate-800 file:px-3 file:py-2 file:text-white disabled:opacity-50"
      />
    </div>
  );
}
