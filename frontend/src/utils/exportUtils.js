import { saveAs } from 'file-saver';
import jsPDF from 'jspdf';
import 'jspdf-autotable';
import { formatServerDateTime } from './serverTime';
// Day 20: which course's files the chat answered from, so its citations can be traced back.
export const projectLine = (projectName) => `Project: ${projectName || 'none'}`;

/**
 * Markdown text of a chat (exported as a .md file by exportChatAsMarkdown)
 */
export const chatMarkdown = (messages, sessionTitle = 'Chat Export', projectName = null) => {
  let markdown = `# ${sessionTitle}\n\n`;
  markdown += `**${projectLine(projectName)}**\n\n`;
  markdown += `*Exported on ${new Date().toLocaleString()}*\n\n`;
  markdown += `---\n\n`;

  messages.forEach((message, index) => {
    const role = message.role === 'user' ? '**You**' : '**Assistant**';
    // Messages sent in this visit have no server time until the chat is reloaded.
    const timestamp = formatServerDateTime(message.created_at);

    markdown += timestamp ? `### ${role} - *${timestamp}*\n\n` : `### ${role}\n\n`;
    markdown += `${message.content}\n\n`;

    // Add sources if available
    if (message.sources && message.sources.length > 0) {
      markdown += `**Sources:**\n`;
      message.sources.forEach((source, idx) => {
        markdown += `${idx + 1}. ${source}\n`;
      });
      markdown += `\n`;
    }

    markdown += `---\n\n`;
  });

  return markdown;
};

/**
 * Export chat messages as Markdown file
 */
export const exportChatAsMarkdown = (messages, sessionTitle = 'Chat Export', projectName = null) => {
  const blob = new Blob([chatMarkdown(messages, sessionTitle, projectName)], { type: 'text/markdown;charset=utf-8' });
  const filename = `${sanitizeFilename(sessionTitle)}_${Date.now()}.md`;
  saveAs(blob, filename);
};

/**
 * Sanitize filename - remove invalid characters
 */
const sanitizeFilename = (name) => {
  return name
    .replace(/[^a-z0-9]/gi, '_')
    .replace(/_+/g, '_')
    .toLowerCase()
    .substring(0, 50);
};
/**
 * Export chat messages as PDF file
 */
export const exportChatAsPDF = (messages, sessionTitle = 'Chat Export', projectName = null) => {
  const doc = new jsPDF();
  
  // PDF styling
  const pageWidth = doc.internal.pageSize.getWidth();
  const margin = 15;
  const maxWidth = pageWidth - (margin * 2);
  let yPosition = 20;

  // Title
  doc.setFontSize(20);
  doc.setFont(undefined, 'bold');
  doc.text(sessionTitle, margin, yPosition);
  
  yPosition += 10;

  // Project (Day 20)
  doc.setFontSize(11);
  doc.setFont(undefined, 'normal');
  doc.setTextColor(60);
  doc.text(projectLine(projectName), margin, yPosition);
  yPosition += 7;

  // Export date
  doc.setFontSize(10);
  doc.setFont(undefined, 'italic');
  doc.setTextColor(100);
  doc.text(`Exported on ${new Date().toLocaleString()}`, margin, yPosition);
  
  yPosition += 10;
  
  // Separator line
  doc.setDrawColor(200);
  doc.line(margin, yPosition, pageWidth - margin, yPosition);
  yPosition += 10;

  // Process each message
  messages.forEach((message, index) => {
    // Check if we need a new page
    if (yPosition > 260) {
      doc.addPage();
      yPosition = 20;
    }

    // Role header
    doc.setFontSize(12);
    doc.setFont(undefined, 'bold');
    const role = message.role === 'user' ? 'You' : 'Assistant';
    const roleColor = message.role === 'user' ? [59, 130, 246] : [124, 58, 237]; // Blue or Purple
    doc.setTextColor(...roleColor);
    doc.text(role, margin, yPosition);
    
    // Timestamp
    doc.setFontSize(9);
    doc.setFont(undefined, 'normal');
    doc.setTextColor(150);
    const timestamp = formatServerDateTime(message.created_at);
    if (timestamp) {
      doc.text(timestamp, margin + 25, yPosition);
    }
    
    yPosition += 7;

    // Message content
    doc.setFontSize(10);
    doc.setFont(undefined, 'normal');
    doc.setTextColor(0);
    
    const lines = doc.splitTextToSize(message.content, maxWidth);
    lines.forEach(line => {
      if (yPosition > 270) {
        doc.addPage();
        yPosition = 20;
      }
      doc.text(line, margin, yPosition);
      yPosition += 5;
    });

    yPosition += 3;

    // Sources
    if (message.sources && message.sources.length > 0) {
      doc.setFontSize(9);
      doc.setFont(undefined, 'bold');
      doc.setTextColor(100);
      doc.text('Sources:', margin, yPosition);
      yPosition += 5;

      doc.setFont(undefined, 'normal');
      message.sources.forEach((source, idx) => {
        if (yPosition > 275) {
          doc.addPage();
          yPosition = 20;
        }
        const sourceText = `${idx + 1}. ${source}`;
        const sourceLines = doc.splitTextToSize(sourceText, maxWidth - 5);
        sourceLines.forEach(sourceLine => {
          doc.text(sourceLine, margin + 5, yPosition);
          yPosition += 4;
        });
      });
      yPosition += 3;
    }

    // Separator
    yPosition += 5;
    doc.setDrawColor(230);
    doc.line(margin, yPosition, pageWidth - margin, yPosition);
    yPosition += 10;
  });

  // Save PDF
  const filename = `${sanitizeFilename(sessionTitle)}_${Date.now()}.pdf`;
  doc.save(filename);
};
