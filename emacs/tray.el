;;; tray.el --- Capture and review tray items -*- lexical-binding: t; -*-

;; Version: 2026.11.8
;; Package-Requires: ((emacs "29.1"))
;; Keywords: convenience, outlines

;; This file is not part of GNU Emacs.

;;; Commentary:

;; A front end to the `tray' command line program.
;;
;; `tray-capture' opens a buffer for a new note.  `C-c C-c' sends its
;; text and attached files to `tray add', `C-c C-a' attaches a recording
;; or photo, `C-c C-k' aborts and `C-c C-h' sets the hint.
;; When the capture runs in a frame named "tray-capture", finishing it
;; deletes that frame, so a window manager binding can open one with:
;;
;;   emacsclient -c -F '((name . "tray-capture"))' -e '(tray-capture)'
;;
;; `tray-list' shows the notes in a tabulated list with what each holds:
;; `RET' opens a note's read view, `e' its file, `p' plays its first
;; recording, `a' opens its arc target, `d' discards it, `g' refreshes
;; and `/' filters.  While the
;; list is open it refreshes itself whenever the items directory changes,
;; where Emacs has file notification.
;;
;; The read view shows a note's text, each recording with its transcript
;; and each photo, inline where Emacs can display it, a JPEG turned as
;; its Exif orientation says.  `RET' or `f' on a
;; part visits its raw file, `p' plays a recording, `a' opens the note's
;; arc target, `e' visits the note's file, `g' refreshes and `q' quits.
;;
;; An arc target opens with `arc journal show ADDRESS' in a read-only
;; buffer, through `tray-arc-program'.
;;
;; `tray-version' shows this package's version and the program's.
;;
;; Every read and write goes through `tray-program'; the package parses
;; no item files.

;;; Code:

(require 'filenotify)
(require 'seq)
(require 'subr-x)
(require 'tabulated-list)
(require 'text-property-search)
(require 'iso8601)
(require 'exif)

(defgroup tray nil
  "Capture and review tray items."
  :group 'applications
  :prefix "tray-")

(defcustom tray-program "tray"
  "The tray command line program."
  :type 'string)

(defcustom tray-arc-program "arc"
  "The arc command line program, which shows a target's journal entry."
  :type 'string)

(defcustom tray-audio-player '("mpv" "--no-video")
  "Command and arguments that play an audio file given as the last argument."
  :type '(repeat string))

;;;; Calling the program

(defun tray--call (args &optional input)
  "Run `tray-program' with ARGS and return its standard output.
INPUT, when non-nil, is a string sent on standard input.  A non-zero
exit signals a `user-error' carrying the program's standard error."
  (tray--run tray-program args input))

(defun tray--run (program args &optional input)
  "Run PROGRAM with ARGS and return its standard output.
INPUT, when non-nil, is a string sent on standard input.  A non-zero
exit signals a `user-error' carrying the program's standard error."
  (let ((stderr-file (make-temp-file "tray-stderr"))
        (coding-system-for-read 'utf-8-unix)
        (coding-system-for-write 'utf-8-unix))
    (unwind-protect
        (with-temp-buffer
          (let ((status
                 (if input
                     (apply #'call-process-region input nil program
                            nil (list t stderr-file) nil args)
                   (apply #'call-process program nil
                          (list t stderr-file) nil args))))
            (unless (eql status 0)
              (user-error "%s"
                          (let ((stderr (with-temp-buffer
                                          (insert-file-contents stderr-file)
                                          (string-trim (buffer-string)))))
                            (if (string-empty-p stderr)
                                (format "%s: %s exited with %s"
                                        (file-name-nondirectory program)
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

(defun tray--hints ()
  "Return the hint labels every client offers, or nil if unavailable."
  (condition-case nil
      (alist-get 'hints (tray--call-json '("hints" "--json")))
    (error nil)))

;;;; Capture

(defconst tray-capture-buffer-name "*tray capture*"
  "Name of the capture buffer.")

(defconst tray-capture-frame-name "tray-capture"
  "Frame name that marks a frame as dedicated to one capture.")

(defvar-local tray--capture-hint nil
  "Hint sent with the capture, or nil for none.")


(defvar-local tray--capture-frame nil
  "Frame the capture was opened in.")

(defvar-local tray--capture-attachments nil
  "Absolute file names attached to the capture, in the order attached.")

(defvar-keymap tray-capture-mode-map
  :doc "Keymap for `tray-capture-mode'."
  "C-c C-c" #'tray-capture-finish
  "C-c C-k" #'tray-capture-abort
  "C-c C-h" #'tray-capture-set-hint
  "C-c C-a" #'tray-capture-attach)

(defun tray--capture-header-line ()
  "Return the header line of the capture buffer."
  (string-replace
   "%" "%%"
   (format "Tray | hint: %s | %s | C-c C-c send | C-c C-k abort | C-c C-h hint | C-c C-a attach"
           (or tray--capture-hint "no hint")
           (if tray--capture-attachments
               (concat "attached: "
                       (mapconcat #'file-name-nondirectory
                                  tray--capture-attachments ", "))
             "nothing attached"))))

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
  "Send the buffer's text and attached files to tray, then close the capture.
Whitespace-only text with nothing attached is not sent.  On failure the
buffer stays."
  (interactive)
  (let ((text (buffer-substring-no-properties (point-min) (point-max))))
    (if (and (string-match-p "\\`[[:space:]]*\\'" text)
             (not tray--capture-attachments))
        (message "Tray: nothing to send")
      (let ((id (string-trim
                 (tray--call (append '("add" "--source" "emacs")
                                     (and tray--capture-hint
                                          (list "--hint" tray--capture-hint))
                                     (mapcan (lambda (file) (list "--attach" file))
                                             tray--capture-attachments))
                             text))))
        (tray--capture-close)
        (message "Tray: %s" id)))))

(defun tray-capture-attach (file)
  "Attach FILE, a recording or photo, to the capture.
With a prefix argument, remove every attachment instead."
  (interactive
   (list (and (not current-prefix-arg)
              (read-file-name "Attach: " nil nil t))))
  (if (null file)
      (setq tray--capture-attachments nil)
    (let ((name (expand-file-name file)))
      (unless (file-regular-p name)
        (user-error "Not a file: %s" name))
      (setq tray--capture-attachments
            (append tray--capture-attachments (list name)))))
  (force-mode-line-update))

(defun tray-capture-abort ()
  "Close the capture without sending it."
  (interactive)
  (tray--capture-close)
  (message "Tray: capture aborted"))

(defun tray-capture-set-hint (hint)
  "Set the capture's HINT, completing over the hint labels, as tray lists them.
Any text is accepted; an empty HINT clears it."
  (interactive
   (list (completing-read "Hint: " (tray--hints) nil nil
                          nil nil tray--capture-hint)))
  (setq tray--capture-hint (and hint (not (string-empty-p hint)) hint))
  (force-mode-line-update))

;;;; List

(defconst tray-list-buffer-name "*tray*"
  "Name of the item list buffer.")

(defvar-local tray-list--filter nil
  "Case-insensitive filter on the listed rows, or nil for none.")

(defcustom tray-list-refresh-delay 0.5
  "Seconds of quiet in the items directory before the list refreshes."
  :type 'number)

(defvar-local tray-list--watch nil
  "The file notification watch on the items directory, or nil.")

(defvar-local tray-list--timer nil
  "The pending refresh after a change in the items directory, or nil.")

(defvar-keymap tray-list-mode-map
  :doc "Keymap for `tray-list-mode'."
  :parent tabulated-list-mode-map
  "RET" #'tray-list-open
  "a" #'tray-list-arc
  "e" #'tray-list-edit
  "p" #'tray-list-play
  "d" #'tray-list-discard
  "/" #'tray-list-filter)

(defun tray-list--date (created)
  "Return the ISO 8601 time CREATED as local `YYYY-MM-DD HH:MM'."
  (if (and created (not (string-empty-p created)))
      (format-time-string "%Y-%m-%d %H:%M"
                          (encode-time (iso8601-parse created)))
    ""))

(defun tray--duration (seconds)
  "Return SECONDS as M:SS, or H:MM:SS from an hour."
  (if (>= seconds 3600)
      (format "%d:%02d:%02d" (/ seconds 3600) (% (/ seconds 60) 60) (% seconds 60))
    (format "%d:%02d" (/ seconds 60) (% seconds 60))))

(defun tray--parts-of (item kind)
  "Return ITEM's parts of KIND, \"audio\" or \"image\"."
  (seq-filter (lambda (part) (equal (alist-get 'kind part) kind))
              (alist-get 'parts item)))

(defun tray--count (count one many)
  "Return COUNT of a thing called ONE, or MANY when COUNT is not 1."
  (if (= count 1) one (format "%d %s" count many)))

(defun tray-list--holds (item)
  "Return what ITEM holds: its recordings with the first one's duration,
and its photos."
  (let* ((audio (tray--parts-of item "audio"))
         (images (length (tray--parts-of item "image")))
         (duration (and audio (alist-get 'duration (car audio))))
         (words nil))
    (when audio
      (push (concat (tray--count (length audio) "voice" "voices")
                    (if duration (concat " " (tray--duration duration)) ""))
            words))
    (when (> images 0)
      (push (tray--count images "photo" "photos") words))
    (string-join (nreverse words) ", ")))

(defun tray-list--text (item)
  "Return the text column for ITEM: its first line, else the bracketed
hint, else what stands in for a first line."
  (let ((first-line (alist-get 'first_line item))
        (hint (alist-get 'hint item))
        (states (mapcar (lambda (part) (alist-get 'transcript part))
                        (tray--parts-of item "audio"))))
    (cond ((and first-line (not (string-empty-p first-line))) first-line)
          ((and hint (not (string-empty-p hint))) (format "[%s]" hint))
          ((member "pending" states) "(transcribing)")
          ((member "failed" states) "(transcription failed)")
          ((tray--parts-of item "image") "(photo)")
          (t ""))))

(defun tray-list--entry (item)
  "Return the tabulated list entry for ITEM."
  (list item
        (vector (tray-list--date (alist-get 'created item))
                (or (alist-get 'source item) "")
                (or (alist-get 'state item) "")
                (tray-list--holds item)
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

(defun tray-list--id-at (position)
  "Return the ID of the item on the row at POSITION, or nil."
  (alist-get 'id (tabulated-list-get-id position)))

(defun tray-list--goto-id (id)
  "Move point to the row of the item ID; return nil when none shows it."
  (let ((found (save-excursion
                 (goto-char (point-min))
                 (while (and (not (eobp))
                             (not (equal (tray-list--id-at (point)) id)))
                   (forward-line 1))
                 (and (not (eobp)) (point)))))
    (when found
      (goto-char found))))

(defun tray-list--auto-refresh (buffer)
  "Refresh the list in BUFFER, keeping point and each window's point on
the item they were on."
  (when (buffer-live-p buffer)
    (with-current-buffer buffer
      (setq tray-list--timer nil)
      (let ((id (tray-list--id-at (point)))
            (windows (mapcar (lambda (window)
                               (cons window (tray-list--id-at
                                             (window-point window))))
                             (get-buffer-window-list buffer nil t))))
        (condition-case error
            (revert-buffer)
          (user-error (message "Tray: %s" (error-message-string error))))
        (when id
          (tray-list--goto-id id))
        (dolist (entry windows)
          (when (cdr entry)
            (save-excursion
              (when (tray-list--goto-id (cdr entry))
                (set-window-point (car entry) (point))))))))))

(defun tray-list--changed (buffer)
  "Refresh BUFFER once the items directory has been quiet for
`tray-list-refresh-delay' seconds."
  (lambda (_event)
    (when (buffer-live-p buffer)
      (with-current-buffer buffer
        (when (timerp tray-list--timer)
          (cancel-timer tray-list--timer))
        (setq tray-list--timer
              (run-with-timer tray-list-refresh-delay nil
                              #'tray-list--auto-refresh buffer))))))

(defun tray-list--unwatch ()
  "Remove the current buffer's watch and its pending refresh."
  (when tray-list--watch
    (file-notify-rm-watch tray-list--watch)
    (setq tray-list--watch nil))
  (when (timerp tray-list--timer)
    (cancel-timer tray-list--timer)
    (setq tray-list--timer nil)))

(defun tray-list--watch-items ()
  "Watch the configured items directory for the current buffer.
Nothing is watched when file notification is unavailable or the
directory does not exist."
  (let* ((data-dir (alist-get 'data_dir (tray--config)))
         (items (and data-dir (expand-file-name "items" data-dir))))
    (when (and items (not tray-list--watch) (file-directory-p items))
      (setq tray-list--watch
            (condition-case nil
                (file-notify-add-watch items '(change)
                                       (tray-list--changed (current-buffer)))
              (file-notify-error nil)))
      (add-hook 'kill-buffer-hook #'tray-list--unwatch nil t))))

(define-derived-mode tray-list-mode tabulated-list-mode "Tray"
  "Major mode listing tray items.

\\{tray-list-mode-map}"
  (setq tabulated-list-format
        [("Date" 16 t)
         ("Source" 11 t)
         ("State" 10 t)
         ("Holds" 18 nil)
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
        (tray-list-mode)
        (tray-list--watch-items))
      (revert-buffer))
    (switch-to-buffer buffer)))

(defun tray-list--item ()
  "Return the item at point, or signal a `user-error'."
  (or (tabulated-list-get-id)
      (user-error "No item at point")))

(defun tray-list-open ()
  "Open the read view of the item at point."
  (interactive)
  (tray-view (alist-get 'id (tray-list--item))))

(defun tray-list-edit ()
  "Visit the file of the item at point."
  (interactive)
  (find-file (alist-get 'path (tray-list--item))))

(defun tray--play (part)
  "Play the recording PART with `tray-audio-player'."
  (let ((file (alist-get 'path part)))
    (if (not file)
        (message "Tray: this recording has been purged")
      (make-process :name "tray-audio"
                    :command (append tray-audio-player (list file))
                    :noquery t)
      (message "Tray: playing %s" (file-name-nondirectory file)))))

(defun tray-list-play ()
  "Play the first recording of the item at point."
  (interactive)
  (let ((audio (car (tray--parts-of (tray-list--item) "audio"))))
    (if audio
        (tray--play audio)
      (message "Tray: this item has no recording"))))

(defun tray--arc-addresses (item)
  "Return the arc addresses of ITEM's targets: each `arc:' target without
its kind."
  (delq nil (mapcar (lambda (target)
                      (and (string-prefix-p "arc:" target)
                           (substring target (length "arc:"))))
                    (alist-get 'targets item))))

(defun tray-open-arc-target (item)
  "Show ITEM's arc target with `arc journal show' in a read-only buffer.
With several arc targets, read which one."
  (let* ((addresses (tray--arc-addresses item))
         (address (cond ((null addresses)
                         (user-error "This item has no arc target"))
                        ((null (cdr addresses)) (car addresses))
                        (t (completing-read "Arc target: " addresses nil t))))
         (text (tray--run tray-arc-program (list "journal" "show" address)))
         (buffer (get-buffer-create (format "*arc: %s*" address))))
    (with-current-buffer buffer
      (let ((inhibit-read-only t))
        (erase-buffer)
        (insert text)
        (goto-char (point-min)))
      (special-mode))
    (pop-to-buffer buffer)))

(defun tray-list-arc ()
  "Show the arc target of the item at point."
  (interactive)
  (tray-open-arc-target (tray-list--item)))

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

;;;; Read view

(defvar-local tray-view--item nil
  "The item the read view shows, as `tray show --json' gives it.")

(defvar-keymap tray-view-mode-map
  :doc "Keymap for `tray-view-mode'."
  :parent special-mode-map
  "RET" #'tray-view-open-part
  "f" #'tray-view-open-part
  "p" #'tray-view-play
  "a" #'tray-view-arc
  "e" #'tray-view-edit
  "n" #'tray-view-next-part
  "TAB" #'tray-view-next-part)

(define-derived-mode tray-view-mode special-mode "Tray-View"
  "Major mode reading one tray item: its text, transcripts and photos.

\\{tray-view-mode-map}"
  (setq-local revert-buffer-function #'tray-view--revert)
  (setq-local truncate-lines nil)
  (visual-line-mode 1))

(defun tray-view--heading (text)
  "Insert TEXT as a heading line."
  (insert (propertize text 'face 'bold) "\n"))

(defconst tray--exif-orientations
  '((2 0 t) (3 180 nil) (4 180 t) (5 90 t) (6 90 nil) (7 270 t) (8 270 nil))
  "Each Exif orientation code that turns a photo, with its clockwise
rotation in degrees and whether the turned photo is then mirrored
left to right, the order Emacs applies `:rotation' and `:flip' in.")

(defun tray--photo-orientation (file)
  "Return the Exif orientation of the JPEG FILE as (DEGREES FLIP), or nil.
Nil when FILE has no orientation tag, an upright one, or Exif that
cannot be parsed.  A tag's two-byte value read from its four-byte
slot lands in the high half when the file is big-endian, so a value
above #xffff is shifted down."
  (when-let* ((exif (ignore-errors (exif-parse-file file)))
              (code (exif-field 'orientation exif))
              ((natnump code)))
    (cdr (assq (if (> code #xffff) (ash code -16) code)
               tray--exif-orientations))))

(defun tray--photo-image (file type width height)
  "Return an image of the photo FILE of TYPE fitting WIDTH by HEIGHT as shown.
A JPEG is turned and mirrored as its Exif orientation says, and the
sides it fits are swapped with a quarter turn."
  (pcase-let ((`(,degrees ,flip) (and (eq type 'jpeg)
                                      (tray--photo-orientation file))))
    (when (memql degrees '(90 270))
      (setq width (prog1 height (setq height width))))
    (apply #'create-image file type nil :max-width width :max-height height
           (append (and degrees (list :rotation degrees))
                   (and flip (list :flip t))))))

(defun tray-view--image (part)
  "Insert the photo PART inline when Emacs can display it, else a line
naming its file."
  (let* ((file (alist-get 'path part))
         (type (and file (image-supported-file-p file))))
    (if (and type (display-images-p) (image-type-available-p type))
        (insert-image (tray--photo-image file type 800 600) "[photo]")
      (insert (format "[photo: %s]" (or file "purged"))))
    (insert "\n")))

(defun tray-view--part (part number)
  "Insert the part PART, the NUMBERth of its item."
  (let ((start (point))
        (audio (equal (alist-get 'kind part) "audio"))
        (duration (alist-get 'duration part))
        (width (alist-get 'width part))
        (height (alist-get 'height part)))
    (insert "\n")
    (tray-view--heading
     (string-join
      (delq nil
            (list (format "Part %d: %s" number (if audio "recording" "photo"))
                  (alist-get 'type part)
                  (and duration (tray--duration duration))
                  (and width height (format "%dx%d" width height))
                  (and audio (format "transcript %s"
                                     (alist-get 'transcript part)))))
      ", "))
    (if (not audio)
        (tray-view--image part)
      (let ((text (alist-get 'transcript_text part)))
        (insert (if (and text (not (string-empty-p (string-trim text))))
                    (string-trim-right text)
                  "(no transcript)")
                "\n")))
    (put-text-property start (point) 'tray-part part)))

(defun tray-view--insert (item)
  "Insert ITEM's read view."
  (let ((targets (alist-get 'targets item))
        (note (alist-get 'note item))
        (hint (alist-get 'hint item)))
    (tray-view--heading (format "%s  %s  %s"
                                (tray-list--date (alist-get 'created item))
                                (alist-get 'source item)
                                (alist-get 'state item)))
    (when hint (insert "Hint: " hint "\n"))
    (when targets (insert "Targets: " (string-join targets " ") "\n"))
    (when note (insert "Note: " note "\n"))
    (insert "\n")
    (let ((text (alist-get 'text item)))
      (insert (if (string-empty-p (string-trim (or text ""))) "(no text)" text))
      (unless (bolp) (insert "\n")))
    (seq-do-indexed (lambda (part index) (tray-view--part part (1+ index)))
                    (alist-get 'parts item))))

(defun tray-view--draw (item &optional line)
  "Draw ITEM, as `tray show --json' prints it, with point on LINE."
  (let ((inhibit-read-only t))
    (setq tray-view--item item)
    (erase-buffer)
    (tray-view--insert item)
    (goto-char (point-min))
    (forward-line (1- (or line 1)))))

(defun tray-view--revert (&rest _)
  "Fetch the item again and redraw the read view."
  (tray-view--draw
   (tray--call-json (list "show" (alist-get 'id tray-view--item) "--json"))
   (line-number-at-pos)))

;;;###autoload
(defun tray-view (id)
  "Show the tray item ID: its text, each transcript and each photo.
ID is a full item ID or its four-character tail, resolved by `tray show'
into the note's buffer, named by its full ID."
  (interactive "sItem ID: ")
  (let* ((item (tray--call-json (list "show" id "--json")))
         (buffer (get-buffer-create (format "*tray: %s*" (alist-get 'id item)))))
    (with-current-buffer buffer
      (let ((line (and (derived-mode-p 'tray-view-mode) (line-number-at-pos))))
        (tray-view-mode)
        (tray-view--draw item line)))
    (pop-to-buffer buffer)))

(defun tray-view--part-at-point ()
  "Return the part at point, or signal a `user-error'."
  (or (get-text-property (point) 'tray-part)
      (user-error "No part at point")))

(defun tray-view-open-part ()
  "Visit the raw file of the part at point."
  (interactive)
  (let ((file (alist-get 'path (tray-view--part-at-point))))
    (if file
        (find-file file)
      (user-error "This part has been purged"))))

(defun tray-view-play ()
  "Play the recording at point, or the item's first recording."
  (interactive)
  (let ((part (or (get-text-property (point) 'tray-part)
                  (car (tray--parts-of tray-view--item "audio")))))
    (if (and part (equal (alist-get 'kind part) "audio"))
        (tray--play part)
      (message "Tray: no recording here"))))

(defun tray-view-arc ()
  "Show the arc target of the item in view."
  (interactive)
  (tray-open-arc-target tray-view--item))

(defun tray-view-edit ()
  "Visit the item's file."
  (interactive)
  (find-file (alist-get 'path tray-view--item)))

(defun tray-view-next-part ()
  "Move to the next part, wrapping to the first."
  (interactive)
  (let ((next (or (text-property-search-forward 'tray-part nil nil t)
                  (progn (goto-char (point-min))
                         (text-property-search-forward 'tray-part nil nil t)))))
    (if next
        (goto-char (prop-match-beginning next))
      (message "Tray: this item has no parts"))))

;;;; Version

(defconst tray-package-version
  (eval-when-compile
    (require 'lisp-mnt)
    (lm-version (or (macroexp-file-name) buffer-file-name)))
  "The release in this file's `Version:' header.")

;;;###autoload
(defun tray-version ()
  "Show this package's version and, when `tray-program' is found, its own.
Return the text shown."
  (interactive)
  (let* ((program (executable-find tray-program))
         (cli (when program
                (condition-case err
                    (string-trim (tray--run program '("--version")))
                  (user-error (error-message-string err))))))
    (message "tray.el %s%s" tray-package-version
             (if cli (concat ", " cli) ""))))

(provide 'tray)
;;; tray.el ends here
