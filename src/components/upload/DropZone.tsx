import React, { useRef, useState } from 'react';
import { FileText, Upload } from 'lucide-react';
import { SUPPORTED_ACCEPT } from '../../lib/documents';
import { cn } from '../../lib/utils';
import { Button } from '../common/Button';

interface DropZoneProps {
  onFilesSelected: (files: File[]) => void;
  maxSizeMb: number;
  disabled?: boolean;
}

export const DropZone: React.FC<DropZoneProps> = ({ onFilesSelected, maxSizeMb, disabled = false }) => {
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    if (!disabled) setIsDragOver(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
    if (disabled) return;
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      onFilesSelected(Array.from(e.dataTransfer.files));
    }
  };

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      onFilesSelected(Array.from(e.target.files));
    }
    e.target.value = '';
  };

  return (
    <div
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        'relative border-2 border-dashed rounded-xl p-8 sm:p-10 text-center transition-all duration-200 bg-white shadow-soft',
        disabled && 'opacity-60',
        isDragOver
          ? 'border-[#B6D894] bg-[#EFFCE1]/70'
          : 'border-[#CBD2DC] hover:border-[#35415A]/50',
      )}
    >
      <input
        type="file"
        ref={fileInputRef}
        onChange={handleFileInputChange}
        multiple
        accept={SUPPORTED_ACCEPT}
        className="hidden"
        aria-label="Choose research documents to upload"
      />

      <div className="flex flex-col items-center justify-center max-w-lg mx-auto gap-3">
        <div className="w-12 h-12 rounded-xl bg-[#E0F8C7] border border-[#B6D894] flex items-center justify-center text-[#202735]">
          <FileText className="w-5 h-5" aria-hidden="true" />
        </div>

        <div>
          <p className="text-sm font-semibold text-[#202735]">Drag and drop research documents here</p>
          <p className="text-xs text-[#737D8C] mt-1">
            Multi-file upload · PDF, DOCX, DOC, TXT, MD, PPTX, XLSX &amp; CSV · up to {maxSizeMb} MB each
          </p>
        </div>

        <Button
          type="button"
          variant="primary"
          size="sm"
          disabled={disabled}
          leftIcon={<Upload className="w-3.5 h-3.5" />}
          onClick={() => fileInputRef.current?.click()}
        >
          Browse files
        </Button>
      </div>
    </div>
  );
};
