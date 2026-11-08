;;; tray.el --- Capture and review tray items -*- lexical-binding: t; -*-

;; Version: 0.1
;; Package-Requires: ((emacs "29.1"))
;; Keywords: convenience, outlines

;; This file is not part of GNU Emacs.

;;; Commentary:

;; A front end to the `tray' command line program.
;;
;; `tray-capture' opens a buffer for a new item.  `C-c C-c' sends its
;; text to `tray add', `C-c C-k' aborts and `C-c C-h' sets the hint.
;; When the capture runs in a frame named "tray-capture", finishing it
;; deletes that frame, so a window manager binding can open one with:
;;
;;   emacsclient -c -F '((name . "tray-capture"))' -e '(tray-capture)'
;;
;; `tray-list' shows the items in a tabulated list: `RET' opens the item
;; file, `p' plays its audio, `d' discards it, `g' refreshes and `/'
;; filters.
;;
;; Every read and write goes through `tray-program'; the package parses
;; no item files.

;;; Code:

(require 'seq)
(require 'subr-x)
(require 'tabulated-list)
(require 'iso8601)

(defgroup tray nil
  "Capture and review tray items."
  :group 'applications
  :prefix "tray-")

(defcustom tray-program "tray"
  "The tray command line program."
  :type 'string)

(defcustom tray-audio-player '("mpv" "--no-video")
  "Command and arguments that play an audio file given as the last argument."
  :type '(repeat string))

;;;; Calling the program

(defun tray--call (args &optional input)
  "Run `tray-program' with ARGS and return its standard output.
INPUT, when non-nil, is a string sent on standard input.  A non-zero
exit signals a `user-error' carrying the program's standard error."
  (let ((stderr-file (make-temp-file "tray-stderr"))
        (coding-system-for-read 'utf-8-unix)
        (coding-system-for-write 'utf-8-unix))
    (unwind-protect
        (with-temp-buffer
          (let ((status
                 (if input
                     (apply #'call-process-region input nil tray-program
                            nil (list t stderr-file) nil args)
                   (apply #'call-process tray-program nil
                          (list t stderr-file) nil args))))
            (unless (eql status 0)
              (user-error "%s"
                          (let ((stderr (with-temp-buffer
                                          (insert-file-contents stderr-file)
                                          (string-trim (buffer-string)))))
                            (if (string-empty-p stderr)
                                (format "tray: %s exited with %s"
                                        (car args) status)
                              stderr))))
            (buffer-string)))
      (delete-file stderr-file))))

(defun tray--call-json (args)
  "Run `tray-program' with ARGS and parse its standard output as JSON."
  (json-parse-string (tray--call args)
                     :object-type 'alist
                     :array-type 'list
                     :null-object nil
                     :false-object nil))

(defun tray--config ()
  "Return the effective configuration as an alist, or nil if unavailable."
  (condition-case nil
      (tray--call-json '("config" "--json"))
    (error nil)))

;;;; Capture

(defconst tray-capture-buffer-name "*tray capture*"
  "Name of the capture buffer.")

(defconst tray-capture-frame-name "tray-capture"
  "Frame name that marks a frame as dedicated to one capture.")

(defvar-local tray--capture-hint nil
  "Hint sent with the capture, or nil for none.")

(defvar-local tray--capture-destinations nil
  "Destinations offered when reading the hint.")

(defvar-local tray--capture-frame nil
  "Frame the capture was opened in.")

(defvar-keymap tray-capture-mode-map
  :doc "Keymap for `tray-capture-mode'."
  "C-c C-c" #'tray-capture-finish
  "C-c C-k" #'tray-capture-abort
  "C-c C-h" #'tray-capture-set-hint)

(defun tray--capture-header-line ()
  "Return the header line of the capture buffer."
  (format "Tray | hint: %s | C-c C-c send | C-c C-k abort | C-c C-h hint"
          (string-replace "%" "%%" (or tray--capture-hint "no hint"))))

(define-minor-mode tray-capture-mode
  "Minor mode for the tray capture buffer.

\\{tray-capture-mode-map}"
  :lighter " Tray"
  (if tray-capture-mode
      (setq header-line-format '(:eval (tray--capture-header-line)))
    (kill-local-variable 'header-line-format)))

(defun tray--capture-major-mode (format)
  "Return the major mode function for the item FORMAT."
  (cond ((equal format "org") #'org-mode)
        ((fboundp 'markdown-mode) #'markdown-mode)
        (t #'text-mode)))

;;;###autoload
(defun tray-capture ()
  "Open the capture buffer in the selected window.
The major mode follows the configured item format."
  (interactive)
  (let ((buffer (get-buffer tray-capture-buffer-name)))
    (unless buffer
      (let ((config (tray--config)))
        (setq buffer (get-buffer-create tray-capture-buffer-name))
        (with-current-buffer buffer
          (funcall (tray--capture-major-mode (alist-get 'format config)))
          (setq tray--capture-destinations (alist-get 'destinations config))
          (tray-capture-mode 1))))
    (with-current-buffer buffer
      (setq tray--capture-frame (selected-frame)))
    (switch-to-buffer buffer)))

(defun tray--capture-close ()
  "Kill the capture buffer and delete its frame when dedicated to capture."
  (let ((frame tray--capture-frame))
    (kill-buffer (current-buffer))
    (when (and (frame-live-p frame)
               (equal (frame-parameter frame 'name) tray-capture-frame-name))
      (delete-frame frame))))

(defun tray-capture-finish ()
  "Send the buffer's text to tray, then close the capture.
Whitespace-only text is not sent.  On failure the buffer stays."
  (interactive)
  (let ((text (buffer-substring-no-properties (point-min) (point-max))))
    (if (string-match-p "\\`[[:space:]]*\\'" text)
        (message "Tray: nothing to send")
      (let ((id (string-trim
                 (tray--call (append '("add" "--source" "emacs")
                                     (and tray--capture-hint
                                          (list "--hint" tray--capture-hint)))
                             text))))
        (tray--capture-close)
        (message "Tray: %s" id)))))

(defun tray-capture-abort ()
  "Close the capture without sending it."
  (interactive)
  (tray--capture-close)
  (message "Tray: capture aborted"))

(defun tray-capture-set-hint (hint)
  "Set the capture's HINT, completing over the configured destinations.
Any text is accepted; an empty HINT clears it."
  (interactive
   (list (completing-read "Hint: " tray--capture-destinations nil nil
                          nil nil tray--capture-hint)))
  (setq tray--capture-hint (and hint (not (string-empty-p hint)) hint))
  (force-mode-line-update))

;;;; List

(defconst tray-list-buffer-name "*tray*"
  "Name of the item list buffer.")

(defvar-local tray-list--filter nil
  "Case-insensitive filter on the listed rows, or nil for none.")

(defvar-keymap tray-list-mode-map
  :doc "Keymap for `tray-list-mode'."
  :parent tabulated-list-mode-map
  "RET" #'tray-list-open
  "p" #'tray-list-play
  "d" #'tray-list-discard
  "/" #'tray-list-filter)

(defun tray-list--date (created)
  "Return the ISO 8601 time CREATED as local `YYYY-MM-DD HH:MM'."
  (if (and created (not (string-empty-p created)))
      (format-time-string "%Y-%m-%d %H:%M"
                          (encode-time (iso8601-parse created)))
    ""))

(defun tray-list--text (item)
  "Return the text column for ITEM."
  (let ((first-line (alist-get 'first_line item))
        (hint (alist-get 'hint item)))
    (cond ((and first-line (not (string-empty-p first-line))) first-line)
          ((and hint (not (string-empty-p hint))) (format "[%s]" hint))
          ((equal (alist-get 'transcript item) "pending") "(transcribing)")
          (t ""))))

(defun tray-list--entry (item)
  "Return the tabulated list entry for ITEM."
  (list item
        (vector (tray-list--date (alist-get 'created item))
                (or (alist-get 'source item) "")
                (or (alist-get 'state item) "")
                (or (alist-get 'duration item) "")
                (tray-list--text item))))

(defun tray-list--matches (item filter)
  "Return non-nil when ITEM's text, hint, source or state contains FILTER.
The comparison ignores case."
  (let ((needle (downcase filter)))
    (seq-some (lambda (field)
                (and field (string-search needle (downcase field))))
              (list (tray-list--text item)
                    (alist-get 'hint item)
                    (alist-get 'source item)
                    (alist-get 'state item)))))

(defun tray-list--refresh ()
  "Fetch the items and rebuild `tabulated-list-entries'."
  (let ((items (alist-get 'items (tray--call-json '("list" "--json"))))
        (filter tray-list--filter))
    (setq tabulated-list-entries
          (mapcar #'tray-list--entry
                  (if filter
                      (seq-filter (lambda (item)
                                    (tray-list--matches item filter))
                                  items)
                    items)))
    (setq mode-line-process
          (and filter (list " filter: " (string-replace "%" "%%" filter))))))

(define-derived-mode tray-list-mode tabulated-list-mode "Tray"
  "Major mode listing tray items.

\\{tray-list-mode-map}"
  (setq tabulated-list-format
        [("Date" 16 t)
         ("Source" 11 t)
         ("State" 10 t)
         ("Voice" 6 nil)
         ("Text" 0 nil)])
  (setq tabulated-list-padding 1)
  (add-hook 'tabulated-list-revert-hook #'tray-list--refresh nil t)
  (tabulated-list-init-header))

;;;###autoload
(defun tray-list ()
  "List tray items."
  (interactive)
  (let ((buffer (get-buffer-create tray-list-buffer-name)))
    (with-current-buffer buffer
      (unless (derived-mode-p 'tray-list-mode)
        (tray-list-mode))
      (revert-buffer))
    (switch-to-buffer buffer)))

(defun tray-list--item ()
  "Return the item at point, or signal a `user-error'."
  (or (tabulated-list-get-id)
      (user-error "No item at point")))

(defun tray-list-open ()
  "Visit the file of the item at point."
  (interactive)
  (find-file (alist-get 'path (tray-list--item))))

(defun tray-list-play ()
  "Play the audio of the item at point with `tray-audio-player'."
  (interactive)
  (let ((audio (alist-get 'audio (tray-list--item))))
    (if (not audio)
        (message "Tray: this item has no audio")
      (make-process :name "tray-audio"
                    :command (append tray-audio-player (list audio))
                    :noquery t)
      (message "Tray: playing %s" (file-name-nondirectory audio)))))

(defun tray-list-discard ()
  "Discard the item at point after confirmation, then refresh."
  (interactive)
  (let ((id (alist-get 'id (tray-list--item))))
    (when (y-or-n-p (format "Discard %s? " id))
      (tray--call (list "triage" id "--state" "discarded"))
      (revert-buffer)
      (message "Tray: discarded %s" id))))

(defun tray-list-filter (filter)
  "Show only rows whose text, hint, source or state contains FILTER.
The match ignores case.  An empty FILTER shows every row."
  (interactive (list (read-string "Filter: " tray-list--filter)))
  (setq tray-list--filter (and (not (string-empty-p filter)) filter))
  (revert-buffer))

(provide 'tray)
;;; tray.el ends here
