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
;; `RET' opens a note's read view, `e' its file, `a' its arc target,
;; `d' discards it, `A' archives an open note or unarchives an archived
;; one, `g' refreshes and `/' filters.  Archived notes are left out until
;; `H' shows them.  The rows sort by state, open notes first; `o' sorts
;; by the next column and `r' reverses the order, and the list opens
;; sorted as it last was, in a later Emacs too.
;;
;; The list and each read view refresh themselves whenever the items
;; directory changes, where Emacs has file notification.
;;
;; The read view shows a note's text, each recording with its transcript
;; and each photo, inline where Emacs can display it, a JPEG turned as
;; its Exif orientation says.  `TAB' and `S-TAB' move between parts,
;; `RET' or `f' on a photo opens it in a buffer of its own and on a
;; recording visits its raw file, `a' opens the note's arc target, `A'
;; archives or unarchives the note, `e' visits the note's file and `g'
;; refreshes.
;;
;; A photo's buffer shows it standing as in the read view, fitting the
;; window: `+' and `-' zoom, `0' fits it again, `f' visits its raw file,
;; `w' copies the raw file's name and `q' closes the buffer.
;;
;; In both, `n', `p', `j', `k' and the arrows only move point, `q' kills
;; the buffer with its window and `C-c C-k' kills the buffer alone.  In a
;; frame named "tray-list", `q' on the last tray buffer deletes the frame,
;; so a window manager binding can open the list in a frame of its own:
;;
;;   emacsclient -c -F '((name . "tray-list"))' -e '(tray-list)'
;;
;; One recording plays at a time, through `tray-audio-player'.  `P' plays
;; the recording at point, which in the list is the note's first, and
;; pauses or resumes it when it is the one playing; `s' stops it, and `,'
;; and `.' seek.  While it plays, a line above every tray buffer shows
;; its position, and the list marks its note.  Playback stops when the
;; last tray buffer is killed.
;;
;; An arc target opens with `arc journal show ADDRESS' in a read-only
;; buffer, through `tray-arc-program'.
;;
;; `tray-version' shows this package's version and the program's.
;;
;; Every read and write goes through `tray-program'; the package parses
;; no item files.

;;; Code:

(require 'cl-lib)
(require 'filenotify)
(require 'seq)
(require 'subr-x)
(require 'tabulated-list)
(require 'text-property-search)
(require 'iso8601)
(require 'multisession)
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
  "Command and arguments that play an audio file given as the last argument.
When the program is mpv, tray also pauses and seeks it and follows its
position.  Any other player is only started and stopped."
  :type '(repeat string))

(defcustom tray-seek-seconds 5
  "Seconds one seek moves the recording that is playing."
  :type 'number)

(defface tray-date '((t :inherit shadow))
  "Face for a note's date.")

(defface tray-source '((t :inherit font-lock-keyword-face))
  "Face for where a note came from.")

(defface tray-state-open '((t :inherit bold))
  "Face for the state of a note waiting for triage.")

(defface tray-state-archived '((t :inherit warning :weight normal))
  "Face for the state of a note set aside, out of the open list.")

(defface tray-state-triaged '((t :inherit success))
  "Face for the state of a triaged note.")

(defface tray-state-discarded '((t :inherit shadow))
  "Face for the state of a discarded note.")

(defface tray-holds '((t :inherit font-lock-constant-face))
  "Face for what a note holds: its recordings and photos.")

(defface tray-hint '((t :inherit font-lock-type-face))
  "Face for a note's hint.")

(defface tray-placeholder '((t :inherit shadow :slant italic))
  "Face for words standing in for text a note lacks.")

(defface tray-failed '((t :inherit warning :slant italic))
  "Face for a transcription that failed.")

(defface tray-heading '((t :inherit font-lock-function-name-face :weight bold))
  "Face for a heading of the read view.")

(defface tray-label '((t :inherit shadow))
  "Face for a field's label in the read view.")

(defface tray-rule '((t :inherit shadow :strike-through t))
  "Face for the rule above each part of the read view.")

(defface tray-playing '((t :inherit success :weight bold))
  "Face for the mark of the recording that is playing.")

(defface tray-player-elapsed '((t :inherit success))
  "Face for the played length of the player's bar.")

(defface tray-player-remaining '((t :inherit shadow))
  "Face for the length of the player's bar still to play.")

(defface tray-player-key '((t :inherit help-key-binding))
  "Face for a key named on the player's line.")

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

(defconst tray-list-frame-name "tray-list"
  "Frame name that marks a frame as opened for the list.")

(defcustom tray-refresh-delay 0.5
  "Seconds of quiet in the items directory before tray buffers refresh."
  :type 'number)

(defvar-local tray--watch nil
  "The file notification watch on the items directory, or nil.")

(defvar-local tray--refresh-timer nil
  "The pending refresh after a change in the items directory, or nil.")

(defvar-local tray--refresh-function nil
  "Function that refreshes the buffer after the items directory changed.")

(defconst tray-list--state-order '("open" "archived" "filed" "done" "discarded")
  "The note states in the order the list sorts them.")

(defvar-local tray-list--archived nil
  "Non-nil while the list shows the archived notes too.")

(define-multisession-variable tray-list--sort '("State")
  "The list's sort, as `tabulated-list-sort-key' holds it."
  :package "tray"
  :key "list-sort")

(defvar-local tray-list--items nil
  "The items the list shows, as `tray list --json' gives them.")

(defvar-keymap tray-common-map
  :doc "Keys the list and the read view share.
Moving point is all that `n', `p', `j' and `k' do."
  "n" #'next-line
  "p" #'previous-line
  "j" #'next-line
  "k" #'previous-line
  "P" #'tray-play
  "s" #'tray-stop
  "," #'tray-seek-backward
  "." #'tray-seek-forward
  "q" #'tray-quit
  "C-c C-k" #'tray-kill-buffer)

(defvar-keymap tray-list-mode-map
  :doc "Keymap for `tray-list-mode'."
  :parent (make-composed-keymap tray-common-map tabulated-list-mode-map)
  "RET" #'tray-list-open
  "a" #'tray-list-arc
  "e" #'tray-list-edit
  "d" #'tray-list-discard
  "A" #'tray-list-archive
  "H" #'tray-list-toggle-archived
  "/" #'tray-list-filter
  "o" #'tray-list-sort-next
  "r" #'tray-list-sort-reverse)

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
and its photos.  A mark leads it while one of the recordings plays."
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
    (concat (and (seq-some #'tray--playing-p audio)
                 (propertize "▶ " 'face 'tray-playing))
            (propertize (string-join (nreverse words) ", ")
                        'face 'tray-holds))))

(defun tray-list--text (item)
  "Return the text column for ITEM: its first line, else the bracketed
hint, else what stands in for a first line."
  (let ((first-line (alist-get 'first_line item))
        (hint (alist-get 'hint item))
        (states (mapcar (lambda (part) (alist-get 'transcript part))
                        (tray--parts-of item "audio"))))
    (cond ((and first-line (not (string-empty-p first-line))) first-line)
          ((and hint (not (string-empty-p hint)))
           (propertize (format "[%s]" hint) 'face 'tray-hint))
          ((member "pending" states)
           (propertize "(transcribing)" 'face 'tray-placeholder))
          ((member "failed" states)
           (propertize "(transcription failed)" 'face 'tray-failed))
          ((tray--parts-of item "image")
           (propertize "(photo)" 'face 'tray-placeholder))
          (t ""))))

(defun tray--state (state)
  "Return the note state STATE in its face."
  (propertize (or state "")
              'face (pcase state
                      ("open" 'tray-state-open)
                      ("archived" 'tray-state-archived)
                      ("discarded" 'tray-state-discarded)
                      (_ 'tray-state-triaged))))

(defun tray-list--entry (item)
  "Return the tabulated list entry for ITEM."
  (list item
        (vector (propertize (tray-list--date (alist-get 'created item))
                            'face 'tray-date)
                (propertize (or (alist-get 'source item) "")
                            'face 'tray-source)
                (tray--state (alist-get 'state item))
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

(defun tray-list--state-before-p (one other)
  "Return non-nil when entry ONE's state sorts before entry OTHER's.
States outside `tray-list--state-order' sort last."
  (let ((rank (lambda (entry)
                (or (seq-position tray-list--state-order
                                  (alist-get 'state (car entry)))
                    (length tray-list--state-order)))))
    (< (funcall rank one) (funcall rank other))))

(defun tray-list--sortable ()
  "Return the names of the columns the list sorts by."
  (seq-keep (pcase-lambda (`(,name ,_ ,sort)) (and sort name))
            tabulated-list-format))

(defun tray-list--stored-sort ()
  "Return the sort the last list was left in, when it names a column."
  (let ((sort (ignore-errors (multisession-value tray-list--sort))))
    (if (member (car-safe sort) (tray-list--sortable))
        sort
      (list "State"))))

(defun tray-list--entries ()
  "Return the tabulated list entries of the items the list shows.
Every print asks for them, so the sort it prints in is stored here,
whichever command chose it."
  (unless (equal tabulated-list-sort-key (tray-list--stored-sort))
    (setf (multisession-value tray-list--sort) tabulated-list-sort-key))
  (mapcar #'tray-list--entry tray-list--items))

(defun tray-list--refresh ()
  "Fetch the items the list shows: those the filter keeps, the archived
ones only while `tray-list--archived' shows them."
  (let ((items (alist-get 'items (tray--call-json '("list" "--json"))))
        (filter tray-list--filter)
        (archived tray-list--archived))
    (setq tray-list--items
          (seq-filter (lambda (item)
                        (and (or archived
                                 (not (equal (alist-get 'state item) "archived")))
                             (or (not filter) (tray-list--matches item filter))))
                      items))
    (setq mode-line-process
          (append (and archived (list " +archived"))
                  (and filter
                       (list " filter: " (string-replace "%" "%%" filter)))))))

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

(defun tray-list--redraw (redraw)
  "Call REDRAW in the list buffer, keeping point and each window's point
on the item they were on."
  (let ((id (tray-list--id-at (point)))
        (windows (mapcar (lambda (window)
                           (cons window (tray-list--id-at
                                         (window-point window))))
                         (get-buffer-window-list nil nil t))))
    (funcall redraw)
    (when id
      (tray-list--goto-id id))
    (dolist (entry windows)
      (when (cdr entry)
        (save-excursion
          (when (tray-list--goto-id (cdr entry))
            (set-window-point (car entry) (point))))))))

(defun tray-list--refresh-in-place ()
  "Refresh the list, keeping point and each window's point on their item."
  (tray-list--redraw #'revert-buffer))

(defun tray--auto-refresh (buffer)
  "Refresh BUFFER with its `tray--refresh-function'."
  (when (buffer-live-p buffer)
    (with-current-buffer buffer
      (setq tray--refresh-timer nil)
      (condition-case error
          (funcall tray--refresh-function)
        (user-error (message "Tray: %s" (error-message-string error)))))))

(defun tray--changed (buffer)
  "Refresh BUFFER once the items directory has been quiet for
`tray-refresh-delay' seconds."
  (lambda (_event)
    (when (buffer-live-p buffer)
      (with-current-buffer buffer
        (when (timerp tray--refresh-timer)
          (cancel-timer tray--refresh-timer))
        (setq tray--refresh-timer
              (run-with-timer tray-refresh-delay nil
                              #'tray--auto-refresh buffer))))))

(defun tray--unwatch ()
  "Remove the current buffer's watch and its pending refresh."
  (when tray--watch
    (file-notify-rm-watch tray--watch)
    (setq tray--watch nil))
  (when (timerp tray--refresh-timer)
    (cancel-timer tray--refresh-timer)
    (setq tray--refresh-timer nil)))

(defun tray--watch-items (refresh)
  "Call REFRESH in the current buffer whenever the items directory changes.
Nothing is watched when file notification is unavailable or the
directory does not exist."
  (let* ((data-dir (alist-get 'data_dir (tray--config)))
         (items (and data-dir (expand-file-name "items" data-dir))))
    (setq tray--refresh-function refresh)
    (when (and items (not tray--watch) (file-directory-p items))
      (setq tray--watch
            (condition-case nil
                (file-notify-add-watch items '(change)
                                       (tray--changed (current-buffer)))
              (file-notify-error nil)))
      (add-hook 'kill-buffer-hook #'tray--unwatch nil t))))

(define-derived-mode tray-list-mode tabulated-list-mode "Tray"
  "Major mode listing tray items.

\\{tray-list-mode-map}"
  (setq tabulated-list-format
        [("Date" 16 t)
         ("Source" 11 t)
         ("State" 10 tray-list--state-before-p)
         ("Holds" 20 nil)
         ("Text" 0 nil)])
  (setq tabulated-list-sort-key (tray-list--stored-sort))
  (setq tabulated-list-padding 1)
  (setq tabulated-list-entries #'tray-list--entries)
  (add-hook 'tabulated-list-revert-hook #'tray-list--refresh nil t)
  (tabulated-list-init-header)
  (hl-line-mode 1)
  (add-hook 'kill-buffer-hook #'tray--stop-with-last-buffer nil t)
  (tray--player-attach))

;;;###autoload
(defun tray-list ()
  "List tray items."
  (interactive)
  (let ((buffer (get-buffer-create tray-list-buffer-name)))
    (with-current-buffer buffer
      (unless (derived-mode-p 'tray-list-mode)
        (tray-list-mode)
        (tray--watch-items #'tray-list--refresh-in-place))
      (revert-buffer))
    (switch-to-buffer buffer)))

(defun tray-list--sort-by (name reversed)
  "Sort the list by the column NAME, REVERSED when non-nil, and say so."
  (setq tabulated-list-sort-key (cons name reversed))
  (tabulated-list-init-header)
  (tray-list--redraw #'tabulated-list-print)
  (message "Tray: sorted by %s%s" (downcase name)
           (if reversed ", reversed" "")))

(defun tray-list-sort-next ()
  "Sort the list by the next column it sorts by, in that column's order."
  (interactive)
  (let ((names (tray-list--sortable)))
    (tray-list--sort-by
     (or (cadr (member (car tabulated-list-sort-key) names)) (car names))
     nil)))

(defun tray-list-sort-reverse ()
  "Reverse the order of the list's sort."
  (interactive)
  (tray-list--sort-by (car tabulated-list-sort-key)
                      (not (cdr tabulated-list-sort-key))))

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

;;;; Playback

(cl-defstruct (tray--playback (:constructor tray--playback-create)
                              (:copier nil))
  "One recording being played."
  file label duration position paused process connection socket ended)

(defvar tray-view--item)

(defvar tray--playback nil
  "The recording that is playing or paused, a `tray--playback', or nil.")

(defun tray--playing-p (part)
  "Return non-nil when the recording PART is the one playing or paused."
  (and tray--playback
       (alist-get 'path part)
       (equal (alist-get 'path part) (tray--playback-file tray--playback))))

(defun tray--tray-buffers ()
  "Return the live list and read view buffers."
  (seq-filter (lambda (buffer)
                (with-current-buffer buffer
                  (derived-mode-p 'tray-list-mode 'tray-view-mode)))
              (buffer-list)))

(defun tray--player-bar (position duration)
  "Return a bar filled as far as POSITION of DURATION, both in seconds."
  (let* ((width 24)
         (filled (min width (max 0 (round (* width (/ (float position)
                                                      (max duration 1))))))))
    (concat (propertize (make-string filled ?━) 'face 'tray-player-elapsed)
            (propertize (make-string (- width filled) ?─)
                        'face 'tray-player-remaining))))

(defun tray--player-keys (&rest keys)
  "Return the player's KEYS, alternating a key and what it does, as a hint."
  (mapconcat (pcase-lambda (`(,key ,does))
               (concat (propertize key 'face 'tray-player-key) " " does))
             (seq-partition keys 2) "  "))

(defun tray--player-line ()
  "Return the line describing the recording that is playing, or nil."
  (when-let* ((playback tray--playback))
    (let ((position (tray--playback-position playback))
          (duration (tray--playback-duration playback))
          (paused (tray--playback-paused playback))
          (controlled (tray--playback-socket playback)))
      (string-replace
       "%" "%%"
       (concat
        " "
        (propertize (cond ((not paused) "▶")
                          ((char-displayable-p ?⏸) "⏸")
                          (t "||"))
                    'face 'tray-playing)
        " "
        (cond ((and position duration)
               (format "%s %s %s"
                       (tray--duration position)
                       (tray--player-bar position duration)
                       (tray--duration duration)))
              (duration (tray--duration duration))
              (t "playing"))
        "  "
        (tray--playback-label playback)
        "   "
        (if controlled
            (tray--player-keys "P" (if paused "resume" "pause")
                               "s" "stop" ", ." "seek")
          (tray--player-keys "s" "stop")))))))

(defun tray--player-attach ()
  "Show the player's line above the current buffer while a recording plays."
  (if tray--playback
      (setq-local tab-line-format '(:eval (tray--player-line)))
    (kill-local-variable 'tab-line-format)))

(defun tray--player-show (&optional marks)
  "Show the player's state in every tray buffer.
With MARKS, also redraw each list, so its rows mark what plays."
  (dolist (buffer (tray--tray-buffers))
    (with-current-buffer buffer
      (tray--player-attach)
      (when (and marks (derived-mode-p 'tray-list-mode))
        (tray-list--redraw #'tabulated-list-print))))
  (force-mode-line-update t))

(defun tray--player-end (playback)
  "Release PLAYBACK's player, connection and socket, and forget it."
  (unless (tray--playback-ended playback)
    (setf (tray--playback-ended playback) t)
    (let ((process (tray--playback-process playback))
          (connection (tray--playback-connection playback))
          (socket (tray--playback-socket playback)))
      (when (process-live-p process)
        (delete-process process))
      (when (process-live-p connection)
        (delete-process connection))
      (when socket
        (delete-directory (file-name-directory socket) t)))
    (when (eq playback tray--playback)
      (setq tray--playback nil)
      (tray--player-show t))))

(defun tray--player-observe (playback name value)
  "Record that PLAYBACK's player reports its property NAME as VALUE."
  (let ((before (list (tray--playback-position playback)
                      (tray--playback-duration playback)
                      (tray--playback-paused playback))))
    (pcase name
      ("time-pos" (when (numberp value)
                    (setf (tray--playback-position playback)
                          (max 0 (floor value)))))
      ("duration" (when (numberp value)
                    (setf (tray--playback-duration playback) (round value))))
      ("pause" (setf (tray--playback-paused playback) (and value t))))
    (unless (equal before (list (tray--playback-position playback)
                                (tray--playback-duration playback)
                                (tray--playback-paused playback)))
      (tray--player-show))))

(defun tray--player-filter (playback)
  "Return a process filter recording what PLAYBACK's player reports.
The player writes one JSON object a line."
  (lambda (connection output)
    (let ((lines (split-string (concat (process-get connection 'pending) output)
                               "\n")))
      (process-put connection 'pending (car (last lines)))
      (dolist (line (butlast lines))
        (when-let* ((event (ignore-errors
                             (json-parse-string line
                                                :object-type 'alist
                                                :null-object nil
                                                :false-object nil)))
                    ((equal (alist-get 'event event) "property-change")))
          (tray--player-observe playback
                                (alist-get 'name event)
                                (alist-get 'data event)))))))

(defun tray--player-send (playback &rest command)
  "Send COMMAND, a command name and its arguments, to PLAYBACK's player."
  (process-send-string
   (tray--playback-connection playback)
   (concat (json-serialize `((command . ,(vconcat command)))) "\n")))

(defun tray--player-connect (playback attempts)
  "Connect to the socket of PLAYBACK's player and observe its state.
The player creates the socket once it has started, so a refused
connection is tried again, ATTEMPTS times in all."
  (when (and (not (tray--playback-ended playback)) (> attempts 0))
    (let* ((socket (tray--playback-socket playback))
           (connection
            (and (file-exists-p socket)
                 (ignore-error file-error
                   (make-network-process
                    :name "tray-player"
                    :family 'local
                    :service socket
                    :coding 'utf-8-unix
                    :noquery t
                    :filter (tray--player-filter playback)
                    :sentinel #'ignore)))))
      (if (not connection)
          (run-with-timer 0.05 nil #'tray--player-connect
                          playback (1- attempts))
        (setf (tray--playback-connection playback) connection)
        (seq-do-indexed
         (lambda (property index)
           (tray--player-send playback "observe_property" (1+ index) property))
         '("time-pos" "duration" "pause"))))))

(defun tray--player-start (file label duration)
  "Play FILE, described by LABEL and lasting DURATION seconds if known."
  (let* ((socket (and (equal (file-name-base (car tray-audio-player)) "mpv")
                      (expand-file-name "mpv"
                                        (make-temp-file "tray-player" t))))
         (playback (tray--playback-create :file file :label label
                                          :duration duration :socket socket)))
    (condition-case error
        (setf (tray--playback-process playback)
              (make-process
               :name "tray-audio"
               :command (append tray-audio-player
                                (and socket
                                     (list (concat "--input-ipc-server="
                                                   socket)))
                                (list file))
               :connection-type 'pipe
               :noquery t
               :sentinel (lambda (process _event)
                           (unless (process-live-p process)
                             (tray--player-end playback)))))
      (file-error
       (tray--player-end playback)
       (user-error "Cannot run %s: %s" (car tray-audio-player)
                   (error-message-string error))))
    (setq tray--playback playback)
    (when socket
      (tray--player-connect playback 100))
    (tray--player-show t)))

(defun tray--label (item part)
  "Return a short description of ITEM's recording PART for the player."
  (let* ((audio (tray--parts-of item "audio"))
         (text (string-trim (substring-no-properties (tray-list--text item))))
         (name (if (string-empty-p text)
                   (tray-list--date (alist-get 'created item))
                 (truncate-string-to-width text 48 nil nil t))))
    (if (cdr audio)
        (format "%s (recording %d of %d)" name
                (1+ (seq-position audio part)) (length audio))
      name)))

(defun tray--controlled-playback ()
  "Return the playback whose player takes commands, or signal a `user-error'."
  (cond ((not tray--playback) (user-error "Nothing is playing"))
        ((not (tray--playback-socket tray--playback))
         (user-error "Only mpv pauses and seeks; `s' stops"))
        ((not (process-live-p (tray--playback-connection tray--playback)))
         (user-error "The player is still starting"))
        (t tray--playback)))

(defun tray--recording-at-point ()
  "Return the item at point and the recording `tray-play' means, as a cons.
In the list that is the note's first recording, in the read view the
recording at point or else the note's first."
  (let* ((item (if (derived-mode-p 'tray-view-mode)
                   tray-view--item
                 (tray-list--item)))
         (part (and (derived-mode-p 'tray-view-mode)
                    (get-text-property (point) 'tray-part))))
    (cons item
          (if (equal (alist-get 'kind part) "audio")
              part
            (car (tray--parts-of item "audio"))))))

(defun tray-play ()
  "Play the recording at point, alone.
When it is the one playing, pause or resume it instead.  Another
recording that was playing stops."
  (interactive)
  (pcase-let ((`(,item . ,part) (tray--recording-at-point)))
    (cond ((not part) (user-error "No recording here"))
          ((not (alist-get 'path part))
           (user-error "This recording has been purged"))
          ((tray--playing-p part) (tray-pause))
          (t (tray-stop)
             (tray--player-start (alist-get 'path part)
                                 (tray--label item part)
                                 (alist-get 'duration part))))))

(defun tray-pause ()
  "Pause the recording that is playing, or resume it."
  (interactive)
  (tray--player-send (tray--controlled-playback) "cycle" "pause"))

(defun tray-stop ()
  "Stop the recording that is playing."
  (interactive)
  (when tray--playback
    (tray--player-end tray--playback)))

(defun tray-seek-forward (&optional seconds)
  "Move the recording that is playing SECONDS on, `tray-seek-seconds' if nil."
  (interactive)
  (tray--player-send (tray--controlled-playback)
                     "seek" (or seconds tray-seek-seconds) "relative"))

(defun tray-seek-backward ()
  "Move the recording that is playing `tray-seek-seconds' back."
  (interactive)
  (tray-seek-forward (- tray-seek-seconds)))

;;;; Leaving a buffer

(defun tray--stop-with-last-buffer ()
  "Stop playback when the buffer being killed is the last tray buffer."
  (unless (remq (current-buffer) (tray--tray-buffers))
    (tray-stop)))

(defun tray-quit ()
  "Kill the buffer and delete its window.
The only window of its frame stays, showing another buffer.  When that
frame is named `tray-list-frame-name' and no tray buffer is left, the
frame is deleted instead."
  (interactive)
  (let ((frame (selected-frame)))
    (if (eq (window-deletable-p) t)
        (kill-buffer-and-window)
      (kill-buffer)
      (when (and (frame-live-p frame)
                 (equal (frame-parameter frame 'name) tray-list-frame-name)
                 (not (tray--tray-buffers)))
        (delete-frame frame)))))

(defun tray-kill-buffer ()
  "Kill the buffer and keep its window."
  (interactive)
  (kill-buffer))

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

(defun tray--archive (item)
  "Archive ITEM when it is open, or unarchive it when it is archived.
Return what was done, \"archived\" or \"unarchived\"."
  (let ((id (alist-get 'id item))
        (state (alist-get 'state item)))
    (pcase state
      ("open" (tray--call (list "archive" id)) "archived")
      ("archived" (tray--call (list "unarchive" id)) "unarchived")
      (_ (user-error "Only an open note is archived, and this one is %s"
                     state)))))

(defun tray-list-archive ()
  "Archive the item at point when it is open, or unarchive it when it is
archived, then refresh."
  (interactive)
  (let* ((item (tray-list--item))
         (done (tray--archive item)))
    (tray-list--refresh-in-place)
    (message "Tray: %s %s" done (alist-get 'id item))))

(defun tray-list-toggle-archived ()
  "Show the archived notes in the list, or leave them out again."
  (interactive)
  (setq tray-list--archived (not tray-list--archived))
  (tray-list--refresh-in-place)
  (message "Tray: %s archived notes"
           (if tray-list--archived "showing" "leaving out")))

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
  :parent (make-composed-keymap tray-common-map special-mode-map)
  "RET" #'tray-view-open-part
  "f" #'tray-view-open-part
  "a" #'tray-view-arc
  "A" #'tray-view-archive
  "e" #'tray-view-edit
  "TAB" #'tray-view-next-part
  "<backtab>" #'tray-view-previous-part)

(define-derived-mode tray-view-mode special-mode "Tray-View"
  "Major mode reading one tray item: its text, transcripts and photos.

\\{tray-view-mode-map}"
  (setq-local revert-buffer-function #'tray-view--revert)
  (setq-local truncate-lines nil)
  (visual-line-mode 1)
  (add-hook 'kill-buffer-hook #'tray--stop-with-last-buffer nil t)
  (tray--player-attach))

(defun tray-view--heading (text)
  "Insert TEXT as a heading line."
  (insert (propertize text 'face 'tray-heading) "\n"))

(defun tray-view--field (label value)
  "Insert a line giving the field LABEL its VALUE."
  (insert (propertize (concat label ":") 'face 'tray-label) " " value "\n"))

(defun tray-view--rule ()
  "Insert a rule across the window."
  (insert (propertize " " 'face 'tray-rule
                      'display '(space :align-to right))
          "\n"))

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

(defun tray--photo-image (file type width height &optional scale)
  "Return an image of the photo FILE of TYPE fitting WIDTH by HEIGHT as shown.
A JPEG is turned and mirrored as its Exif orientation says, and the
sides it fits are swapped with a quarter turn.  SCALE, when given,
sizes the photo before it is fitted."
  (pcase-let ((`(,degrees ,flip) (and (eq type 'jpeg)
                                      (tray--photo-orientation file))))
    (when (memql degrees '(90 270))
      (setq width (prog1 height (setq height width))))
    (apply #'create-image file type nil :max-width width :max-height height
           (append (and scale (list :scale scale))
                   (and degrees (list :rotation degrees))
                   (and flip (list :flip t))))))

(defun tray--displayable-image-type (file)
  "Return the image type of FILE when Emacs can display it, else nil."
  (let ((type (and file (image-supported-file-p file))))
    (and type (display-images-p) (image-type-available-p type) type)))

(defun tray-view--image (part)
  "Insert the photo PART inline when Emacs can display it, else a line
naming its file."
  (let* ((file (alist-get 'path part))
         (type (tray--displayable-image-type file)))
    (if type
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
    (tray-view--rule)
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
                  (propertize "(no transcript)" 'face 'tray-placeholder))
                "\n")))
    (put-text-property start (point) 'tray-part part)))

(defun tray-view--insert (item)
  "Insert ITEM's read view."
  (let ((targets (alist-get 'targets item))
        (note (alist-get 'note item))
        (hint (alist-get 'hint item)))
    (insert (propertize (tray-list--date (alist-get 'created item))
                        'face 'tray-heading)
            "  "
            (propertize (or (alist-get 'source item) "") 'face 'tray-source)
            "  "
            (tray--state (alist-get 'state item))
            "\n")
    (when hint (tray-view--field "Hint" (propertize hint 'face 'tray-hint)))
    (when targets (tray-view--field "Targets" (string-join targets " ")))
    (when note (tray-view--field "Note" note))
    (insert "\n")
    (let ((text (alist-get 'text item)))
      (insert (if (string-empty-p (string-trim (or text "")))
                  (propertize "(no text)" 'face 'tray-placeholder)
                text))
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

(defun tray-view--fetch ()
  "Return the item in view as `tray show --json' gives it now."
  (tray--call-json (list "show" (alist-get 'id tray-view--item) "--json")))

(defun tray-view--revert (&rest _)
  "Fetch the item again and redraw the read view."
  (tray-view--draw (tray-view--fetch) (line-number-at-pos)))

(defun tray-view-archive ()
  "Archive the item in view when it is open, or unarchive it when it is
archived, then redraw it."
  (interactive)
  (let ((done (tray--archive tray-view--item)))
    (revert-buffer)
    (message "Tray: %s %s" done (alist-get 'id tray-view--item))))

(defun tray-view--refresh-if-changed ()
  "Redraw the read view when its item is no longer as drawn."
  (let ((item (tray-view--fetch)))
    (unless (equal item tray-view--item)
      (tray-view--draw item (line-number-at-pos)))))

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
        (unless line
          (tray-view-mode)
          (tray--watch-items #'tray-view--refresh-if-changed))
        (tray-view--draw item line)))
    (pop-to-buffer buffer)))

(defun tray-view--part-at-point ()
  "Return the part at point, or signal a `user-error'."
  (or (get-text-property (point) 'tray-part)
      (user-error "No part at point")))

(defun tray-view-open-part ()
  "Show the photo at point in a buffer of its own, else visit the part's raw file.
The photo stands as the read view shows it.  A recording, and a photo
Emacs cannot display, are visited as their raw file."
  (interactive)
  (let* ((part (tray-view--part-at-point))
         (file (or (alist-get 'path part)
                   (user-error "This part has been purged"))))
    (if (tray--displayable-image-type file)
        (tray-photo-show
         file (format "*tray: %s part %d*" (alist-get 'id tray-view--item)
                      (1+ (seq-position (alist-get 'parts tray-view--item)
                                        part))))
      (find-file file))))

(defun tray-view-arc ()
  "Show the arc target of the item in view."
  (interactive)
  (tray-open-arc-target tray-view--item))

(defun tray-view-edit ()
  "Visit the item's file."
  (interactive)
  (find-file (alist-get 'path tray-view--item)))

(defun tray-view--move-part (search)
  "Move to the part SEARCH finds from point, else from the end it starts at.
SEARCH is `text-property-search-forward' or its backward twin."
  (let* ((forward (eq search #'text-property-search-forward))
         (find (lambda () (funcall search 'tray-part nil nil t)))
         (found (or (funcall find)
                    (progn (goto-char (if forward (point-min) (point-max)))
                           (funcall find)))))
    (if found
        (goto-char (prop-match-beginning found))
      (message "Tray: this item has no parts"))))

(defun tray-view-next-part ()
  "Move to the next part, wrapping to the first."
  (interactive)
  (tray-view--move-part #'text-property-search-forward))

(defun tray-view-previous-part ()
  "Move to the previous part, wrapping to the last."
  (interactive)
  (tray-view--move-part #'text-property-search-backward))

;;;; Photo view

(defconst tray-photo--zoom-step 1.25
  "The factor one zoom in or out changes the photo's size by.")

(defvar-local tray-photo--file nil
  "The raw file of the photo the buffer shows.")

(defvar-local tray-photo--zoom 1
  "The photo's size as a multiple of its size fitting the window.")

(defvar-keymap tray-photo-mode-map
  :doc "Keymap for `tray-photo-mode'."
  :parent special-mode-map
  "+" #'tray-photo-zoom-in
  "=" #'tray-photo-zoom-in
  "-" #'tray-photo-zoom-out
  "0" #'tray-photo-fit
  "f" #'tray-photo-visit-file
  "w" #'tray-photo-copy-file-name
  "q" #'tray-quit
  "C-c C-k" #'tray-kill-buffer)

(define-derived-mode tray-photo-mode special-mode "Tray-Photo"
  "Major mode showing one photo of a tray item, standing as it was taken.
The photo fits the window, times the zoom, and fits again whenever
the window changes size.

\\{tray-photo-mode-map}"
  (setq-local revert-buffer-function (lambda (&rest _) (tray-photo--draw)))
  (add-hook 'window-size-change-functions #'tray-photo--refit nil t))

(defun tray-photo--draw (&optional window)
  "Draw the photo fitting WINDOW times the zoom.
WINDOW defaults to the one showing the buffer, else the selected one."
  (let* ((window (or window (get-buffer-window) (selected-window)))
         (width (round (* tray-photo--zoom (window-body-width window t))))
         (height (round (* tray-photo--zoom (window-body-height window t))))
         (inhibit-read-only t))
    (erase-buffer)
    (insert-image (tray--photo-image
                   tray-photo--file (image-supported-file-p tray-photo--file)
                   width height tray-photo--zoom)
                  "[photo]")
    (goto-char (point-min))))

(defun tray-photo--refit (window)
  "Fit the photo again to WINDOW, which changed size."
  (with-current-buffer (window-buffer window)
    (tray-photo--draw window)))

(defun tray-photo-show (file name)
  "Show the photo FILE fitting a window, in a buffer called NAME.
A JPEG stands as its Exif orientation says, as in the read view."
  (let ((buffer (get-buffer-create name)))
    (with-current-buffer buffer
      (tray-photo-mode)
      (setq tray-photo--file file
            default-directory (file-name-directory file)))
    (pop-to-buffer buffer)
    (tray-photo--draw)))

(defun tray-photo-zoom-in ()
  "Show the photo larger by `tray-photo--zoom-step'."
  (interactive)
  (setq tray-photo--zoom (* tray-photo--zoom tray-photo--zoom-step))
  (tray-photo--draw))

(defun tray-photo-zoom-out ()
  "Show the photo smaller by `tray-photo--zoom-step'."
  (interactive)
  (setq tray-photo--zoom (/ tray-photo--zoom tray-photo--zoom-step))
  (tray-photo--draw))

(defun tray-photo-fit ()
  "Show the photo fitting the window."
  (interactive)
  (setq tray-photo--zoom 1)
  (tray-photo--draw))

(defun tray-photo-visit-file ()
  "Visit the photo's raw file, as stored."
  (interactive)
  (find-file tray-photo--file))

(defun tray-photo-copy-file-name ()
  "Copy the name of the photo's raw file to the kill ring."
  (interactive)
  (kill-new tray-photo--file)
  (message "%s" tray-photo--file))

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
