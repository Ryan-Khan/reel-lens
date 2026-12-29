// Reel Lens v6.0 — Go Concurrent Storyboard Fetcher & Parallel FFmpeg Frame Grabber
// Zero external dependencies (100% Go stdlib). Uses HTTP/2 keep-alive pooling & bounded goroutines.
//
// Modes:
//   reellens-fetch download <jobs.json>
//     jobs.json: {"timeout_s": 8, "max_workers": 8, "jobs": [{"id": "0", "url": "...", "out": "/path/a.jpg"}, ...]}
//   reellens-fetch grab <jobs.json>
//     jobs.json: {"video": "/path/v.mp4", "max_workers": 8, "jobs": [{"id": "1", "time": 0.25, "out": "/path/frame_01.jpg"}, ...]}
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"time"
)

type DLJob struct {
	ID  string `json:"id"`
	URL string `json:"url"`
	Out string `json:"out"`
}

type DLRequest struct {
	TimeoutS   int     `json:"timeout_s"`
	MaxWorkers int     `json:"max_workers"`
	Jobs       []DLJob `json:"jobs"`
}

type GrabJob struct {
	ID   string  `json:"id"`
	Time float64 `json:"time"`
	Out  string  `json:"out"`
}

type GrabRequest struct {
	Video      string    `json:"video"`
	MaxWorkers int       `json:"max_workers"`
	Jobs       []GrabJob `json:"jobs"`
}

type JobResult struct {
	ID    string `json:"id"`
	OK    bool   `json:"ok"`
	Out   string `json:"out,omitempty"`
	Bytes int64  `json:"bytes,omitempty"`
	Err   string `json:"err,omitempty"`
}

type Response struct {
	OK        bool        `json:"ok"`
	Backend   string      `json:"backend"`
	ElapsedMS int64       `json:"elapsed_ms"`
	Total     int         `json:"total"`
	Succeeded int         `json:"succeeded"`
	TotalByte int64       `json:"total_bytes"`
	Results   []JobResult `json:"results"`
}

func runDownload(path string) error {
	t0 := time.Now()
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var req DLRequest
	if err := json.Unmarshal(raw, &req); err != nil {
		return err
	}
	timeout := time.Duration(req.TimeoutS) * time.Second
	if timeout <= 0 {
		timeout = 8 * time.Second
	}
	workers := req.MaxWorkers
	if workers <= 0 || workers > 16 {
		workers = 8
	}

	transport := &http.Transport{
		MaxIdleConns:        workers * 2,
		MaxIdleConnsPerHost: workers,
		IdleConnTimeout:     30 * time.Second,
		ForceAttemptHTTP2:   true,
	}
	client := &http.Client{Transport: transport, Timeout: timeout}

	results := make([]JobResult, len(req.Jobs))
	sem := make(chan struct{}, workers)
	var wg sync.WaitGroup

	for i, job := range req.Jobs {
		wg.Add(1)
		go func(idx int, j DLJob) {
			defer wg.Done()
			sem <- struct{}{}
			defer func() { <-sem }()

			res := JobResult{ID: j.ID}
			httpReq, err := http.NewRequest(http.MethodGet, j.URL, nil)
			if err != nil {
				res.Err = err.Error()
				results[idx] = res
				return
			}
			httpReq.Header.Set("User-Agent", "Mozilla/5.0")
			resp, err := client.Do(httpReq)
			if err != nil {
				res.Err = err.Error()
				results[idx] = res
				return
			}
			defer resp.Body.Close()
			if resp.StatusCode < 200 || resp.StatusCode >= 300 {
				res.Err = fmt.Sprintf("HTTP %d", resp.StatusCode)
				results[idx] = res
				return
			}
			if err := os.MkdirAll(filepath.Dir(j.Out), 0o755); err != nil {
				res.Err = err.Error()
				results[idx] = res
				return
			}
			tmp := j.Out + ".tmp"
			f, err := os.Create(tmp)
			if err != nil {
				res.Err = err.Error()
				results[idx] = res
				return
			}
			n, copyErr := io.Copy(f, io.LimitReader(resp.Body, 8<<20))
			closeErr := f.Close()
			if copyErr != nil || closeErr != nil || n == 0 {
				_ = os.Remove(tmp)
				if copyErr != nil {
					res.Err = copyErr.Error()
				} else if closeErr != nil {
					res.Err = closeErr.Error()
				} else {
					res.Err = "empty response"
				}
				results[idx] = res
				return
			}
			if err := os.Rename(tmp, j.Out); err != nil {
				_ = os.Remove(tmp)
				res.Err = err.Error()
				results[idx] = res
				return
			}
			res.OK = true
			res.Out = j.Out
			res.Bytes = n
			results[idx] = res
		}(i, job)
	}
	wg.Wait()

	out := Response{OK: true, Backend: "go-http2-pool", ElapsedMS: time.Since(t0).Milliseconds(), Total: len(results), Results: results}
	for _, r := range results {
		if r.OK {
			out.Succeeded++
			out.TotalByte += r.Bytes
		}
	}
	return json.NewEncoder(os.Stdout).Encode(out)
}

func runGrab(path string) error {
	t0 := time.Now()
	raw, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var req GrabRequest
	if err := json.Unmarshal(raw, &req); err != nil {
		return err
	}
	workers := req.MaxWorkers
	if workers <= 0 || workers > 16 {
		workers = 8
	}
	results := make([]JobResult, len(req.Jobs))
	sem := make(chan struct{}, workers)
	var wg sync.WaitGroup

	for i, job := range req.Jobs {
		wg.Add(1)
		go func(idx int, j GrabJob) {
			defer wg.Done()
			sem <- struct{}{}
			defer func() { <-sem }()

			res := JobResult{ID: j.ID}
			ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()
			cmd := exec.CommandContext(ctx, "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
				"-ss", fmt.Sprintf("%.2f", j.Time), "-i", req.Video,
				"-frames:v", "1", "-q:v", "3", "-vf", "scale='min(720,iw)':-2", j.Out)
			if err := cmd.Run(); err != nil {
				res.Err = err.Error()
				results[idx] = res
				return
			}
			st, err := os.Stat(j.Out)
			if err != nil || st.Size() == 0 {
				res.Err = "missing output"
				results[idx] = res
				return
			}
			res.OK = true
			res.Out = j.Out
			res.Bytes = st.Size()
			results[idx] = res
		}(i, job)
	}
	wg.Wait()

	out := Response{OK: true, Backend: "go-ffmpeg-pool", ElapsedMS: time.Since(t0).Milliseconds(), Total: len(results), Results: results}
	for _, r := range results {
		if r.OK {
			out.Succeeded++
			out.TotalByte += r.Bytes
		}
	}
	return json.NewEncoder(os.Stdout).Encode(out)
}

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "Usage: reellens-fetch <download|grab> <jobs.json>")
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "download":
		err = runDownload(os.Args[2])
	case "grab":
		err = runGrab(os.Args[2])
	default:
		err = fmt.Errorf("unknown mode %q", os.Args[1])
	}
	if err != nil {
		_ = json.NewEncoder(os.Stdout).Encode(Response{OK: false, Backend: "go"})
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
