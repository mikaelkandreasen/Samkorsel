// Sætter lys/mørk visning før siden tegnes, så der ikke blinker. Valget gemmes i browseren (system, lys eller mørk).
(function(){try{var t=localStorage.getItem('sk_theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t;}catch(e){}})();
