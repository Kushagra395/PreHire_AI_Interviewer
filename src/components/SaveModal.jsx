import React from 'react'
import Modal from './ui/modal'
import { Button } from './button'

const SaveModal = ({
  title = "Are you sure?",
  description = "This action cannot be undone. Confirm to continue.",
  confirmLabel = "Continue",
  isOpen,
  onClose,
  loading,
  onConfirm,
}) => {
  return (
    <Modal
      title={title}
      description={description}
      isOpen={isOpen}
      onClose={onClose}
    >
      <div className="pt-6 space-x-2 flex items-center justify-end w-full">
        <Button disabled={loading} variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button
          disabled={loading}
          className="bg-emerald-600 hover:bg-emerald-800 text-white"
          onClick={onConfirm}
        >
          {loading ? "Working..." : confirmLabel}
        </Button>
      </div>
    </Modal>
  );
};

export default SaveModal
