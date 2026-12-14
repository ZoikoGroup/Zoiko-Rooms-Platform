/**
 * Runs in <head> before the first paint (no imports: it is inlined as a string). Marks
 * <html data-appview> in the Android app or at phone width, the same test as useAppView.
 */
export const APP_VIEW_INLINE_SCRIPT = `(function(){try{var d=document.documentElement;if(navigator.userAgent.indexOf("ZoikoRoomsAndroid")>=0||window.matchMedia("(max-width: 767px)").matches){d.setAttribute("data-appview","1")}else{d.removeAttribute("data-appview")}}catch(e){}})();`;
