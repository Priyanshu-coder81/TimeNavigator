// This listens for messages from your React Popup
console.log("DEBUG: TimeNavigator Content Script Loaded!");

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.action === "SEEK_VIDEO") {
        const video = document.querySelector("video");

        if (video) {
            video.currentTime = request.timestamp;
            video.play();
            sendResponse({ status: "Success", time: request.timestamp });
        } else {
            sendResponse({ status: "Error", message: "No video found" });
        }
    }
});